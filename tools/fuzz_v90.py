#!/usr/bin/env python3
"""Period-compiler differential coverage-guided exploration of V90 progress.

Builds an uninstrumented deciding replay binary and a selectively gcov-
instrumented exploration binary. Both use the period objects and blob.
Coverage is the reconstructed V90Demodulator TU's counter graph, not blob
coverage. Instrumented disagreements must be replayed uninstrumented.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import random
import select
import shlex
import struct
import subprocess
import sys
import time

# Match repository experiment discipline without importing tools/dis.py.
from experiment_toolchain import add_reproduce_bugs
# Avoid shadowing Python's dis when traceback/reporting libraries import it.
sys.path = [p for p in sys.path if Path(p).resolve() != Path(__file__).resolve().parent]
sys.modules.pop('dis', None)

ROOT = Path(__file__).resolve().parent.parent
IMAGE = 'ghcr.io/philpem/gcc-3.4.2-gentoo2005-docker:latest'
DEFAULT_OUT = ROOT / 'build/fuzz/v90demprog'
SOURCE = ROOT / 'src/pump/v90/V90Demodulator.cpp'
DRIVER = ROOT / 'test/fuzz/v90demprog.cpp'
CORPUS = ROOT / 'test/fuzz/corpus/v90demprog'
SIZE = 194


def fingerprint():
    paths = [ROOT / 'Makefile', ROOT / 'test/unit/t_v90demprog.cpp', DRIVER,
             ROOT / 'tools/toolchain/period_inner.sh', ROOT / 'tools/toolchain/period_compat.h']
    for base in ('src', 'include', 'test/harness'):
        paths.extend(p for p in (ROOT / base).rglob('*') if p.is_file())
    h = hashlib.sha256()
    for p in sorted(set(paths)):
        h.update(str(p.relative_to(ROOT)).encode() + b'\0' + p.read_bytes())
    return h.hexdigest()


def docker(command):
    return ['docker', 'run', '--rm', '--platform', 'linux/386',
            '-v', '%s:%s' % (ROOT, ROOT), '-w', str(ROOT), IMAGE] + command


def build(out, negative=False):
    out.mkdir(parents=True, exist_ok=True)
    # Refresh the actual authority, including symbol globalization.
    subprocess.run(['make', 'period', 'T=t_v90demprog', 'J=%d' % os.cpu_count()],
                   cwd=ROOT, check=True)
    config_path = ROOT / 'build/tc_out/.build-config'
    config = dict(line.split(None, 1) for line in config_path.read_text().splitlines())
    if config['image'] != IMAGE:
        raise ValueError('tc baseline image differs; run make tc with the default image')
    flags = shlex.split(config['flags'])
    # Cross-check the experiment command against period's separately recorded
    # flags, not a copied list silently missing a code-generation option.
    required = ['-O3', '-frename-registers', '-march=i386', '-mtune=i686',
                '-mfpmath=387', '-mno-ieee-fp', '-fomit-frame-pointer',
                '-maccumulate-outgoing-args']
    if any(f not in flags for f in required):
        raise ValueError('unexpected baseline flags: ' + config['flags'])
    flags = add_reproduce_bugs(flags + ['-Itest/harness'])
    cxx = shlex.split(config['cxx'])
    fixture_flags = [f for f in cxx if f != '-ffast-math']
    period = ROOT / 'build/period'
    objects = []
    for line in (period / 'objs.list').read_text().splitlines():
        name = Path(line).name
        obj = period / 'testhost' / name
        objects.append(obj if obj.exists() else period / name)
    source_count = len((period / 'srcobjs.list').read_text().splitlines())
    if not source_count or len(objects) != source_count + 5 or not all(p.is_file() for p in objects):
        raise ValueError('expected complete period source set plus five harness objects')
    commands = []
    def command(args):
        commands.append(args)
        print('period fuzz command: ' + shlex.join(args), flush=True)
        subprocess.run(docker(args), cwd=ROOT, check=True)
    command(['sh', '-c', 'gcc --version; "$(gcc -print-prog-name=as)" --version'])
    driver_obj = out / 'driver.o'
    command(['g++', '-c'] + flags + fixture_flags + [str(DRIVER), '-o', str(driver_obj)])
    ref = ROOT / 'build/dsplibs_ref.o'
    command(['gcc', '-static', '-Wl,-N', '-o', str(out / 'replay'), str(driver_obj)]
            + list(map(str, objects)) + [str(ref), '-lm'])
    instrumented_obj = out / 'V90Demodulator.o'
    command(['g++', '-c'] + flags + cxx + ['-fprofile-arcs', '-ftest-coverage',
            str(SOURCE), '-o', str(instrumented_obj)])
    command(['g++', '-c'] + flags + fixture_flags + ['-DPERIOD_FUZZ_GCOV',
            str(DRIVER), '-o', str(out / 'driver-gcov.o')])
    replaced = [instrumented_obj if p.name == 'src_pump_v90_V90Demodulator.o' else p for p in objects]
    if replaced == objects:
        raise ValueError('failed to select V90Demodulator object')
    command(['gcc', '-static', '-Wl,-N', '-o', str(out / 'guided'), str(out / 'driver-gcov.o')]
            + list(map(str, replaced)) + [str(ref), '-lgcov', '-lm'])
    if negative:
        source = SOURCE.read_text()
        old, new = 'samplesInPhase += nofIn;', 'samplesInPhase = nofIn;'
        if source.count(old) != 1:
            raise ValueError('negative-control anchor is not unique')
        mutant = out / 'V90Demodulator-mutant.cpp'
        mutant.write_text(source.replace(old, new))
        obj = out / 'mutant.o'
        command(['g++', '-c'] + flags + cxx + [str(mutant), '-o', str(obj)])
        mutated = [obj if p.name == 'src_pump_v90_V90Demodulator.o' else p for p in objects]
        command(['gcc', '-static', '-Wl,-N', '-o', str(out / 'negative-control'), str(driver_obj)]
                + list(map(str, mutated)) + [str(ref), '-lm'])
    (out / 'manifest.json').write_text(json.dumps(dict(fingerprint=fingerprint(),
        image=IMAGE, baseline=config, commands=commands,
        instrumentation='V90Demodulator.cpp only; period gcov'), indent=2) + '\n')
    # Image runs as root because the Gentoo driver uses whoami. Restore files.
    subprocess.run(docker(['chown', '-R', '%d:%d' % (os.getuid(), os.getgid()), str(out)]), check=True)


class Target:
    def __init__(self, binary):
        self.p = subprocess.Popen([str(binary), '--persistent'], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
        self.index = 0
        self.pending = b''

    def case(self, data, timeout=10):
        if len(data) != SIZE:
            raise ValueError('input must be 194 bytes')
        self.index += 1
        self.p.stdin.write(struct.pack('<I', len(data)) + data)
        self.p.stdin.flush()
        log = []
        deadline = time.monotonic() + timeout
        while True:
            while b'\n' not in self.pending:
                if not select.select([self.p.stdout], [], [], max(0, deadline-time.monotonic()))[0]:
                    self.p.kill()
                    raise RuntimeError('target timed out; partial output: '
                                       + self.pending.decode(errors='replace'))
                chunk = os.read(self.p.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError('target exited without result: '
                                       + (b''.join(log)+self.pending).decode(errors='replace'))
                self.pending += chunk
            line, self.pending = self.pending.split(b'\n', 1)
            line += b'\n'
            log.append(line)
            if line.startswith(b'FUZZ_RESULT '):
                _, index, rc, checks, failures = line.split()
                if (int(index) != self.index or int(checks) <= 0
                        or int(rc) not in (0, 1) or not 0 <= int(failures) <= int(checks)
                        or bool(int(rc)) != bool(int(failures))):
                    raise RuntimeError('invalid result denominator or sequence: ' + repr(line))
                return dict(rc=int(rc), checks=int(checks), failures=int(failures),
                            log=b''.join(log).decode(errors='replace'))

    def close(self):
        self.p.stdin.close()
        self.p.stdout.close()
        return self.p.wait(timeout=10)


def verify_manifest(out):
    data = json.loads((out / 'manifest.json').read_text())
    if data['fingerprint'] != fingerprint():
        raise ValueError('fuzz binaries are stale; rebuild before interpreting results')


def controls(out):
    verify_manifest(out)
    a = (CORPUS / 'constructed-v90.bin').read_bytes()
    b = (CORPUS / 'constructed-v92.bin').read_bytes()
    target = Target(out / 'replay')
    try:
        results = [target.case(x) for x in (a, b, a)]
    finally:
        target.close()
    if any(r['rc'] for r in results) or any(results[0][k] != results[2][k]
                                          for k in ('rc', 'checks', 'failures')):
        raise ValueError('A/B/A replay control failed: ' + repr(results))
    control = subprocess.run([str(out / 'negative-control'), str(CORPUS / 'two-call-counter.bin')],
                             capture_output=True, text=True)
    (out / 'negative-control.log').write_text(control.stdout + control.stderr)
    if control.returncode != 1 or 'FUZZ_RESULT 1 1 ' not in control.stdout:
        raise ValueError('planted source change was not caught: ' + control.stdout)
    print('period fuzz controls: 3/3 A/B/A exact; repeated A identical; '
          '1/1 planted counter mutation caught at two-call-counter.bin')
    target = Target(out / 'guided')
    try:
        guided = [target.case(x) for x in (a, b, a)]
    finally:
        target.close()
    if any(r['rc'] for r in guided):
        raise ValueError('instrumented seed differs; replay decides: ' + repr(guided))
    print('period gcov control: 3/3 instrumented seed cases exact')
    malformed = [b'\xc2\x00', struct.pack('<I', SIZE-1) + a[:-1],
                 struct.pack('<I', SIZE) + a[:-1]]
    for data in malformed:
        result = subprocess.run([str(out / 'replay'), '--persistent'], input=data,
                                capture_output=True, timeout=10)
        if result.returncode != 2 or b'FUZZ_RESULT' in result.stdout:
            raise ValueError('malformed input counted as a differential case')
    print('period input controls: 3/3 malformed frames rejected without a test verdict')


def counters(path):
    """GCC 3.4 .gcda arc counters (not all CFG edges).

    The header and record lengths are checked against the paired notes file.
    Function id/checksum plus arc index identify a counter, not a blob block.
    Reject changed formats rather than interpreting garbage as clean data.
    """
    raw = path.read_bytes()
    notes = path.with_suffix('.gcno').read_bytes()
    if len(raw) % 4 or len(raw) < 12:
        raise ValueError('invalid gcda size')
    words = struct.unpack('<%dI' % (len(raw)//4), raw)
    if raw[:8] != b'adcgG403' or notes[:8] != b'oncgG403' or raw[8:12] != notes[8:12]:
        raise ValueError('expected matching GCC 3.4 gcda/gcno headers')
    i, function, values = 3, None, {}
    while i < len(words):
        if i + 2 > len(words):
            raise ValueError('truncated gcda record')
        tag, length = words[i:i+2]
        i += 2
        if i + length > len(words):
            raise ValueError('gcda record exceeds file')
        payload = words[i:i+length]
        if tag == 0x01000000:
            if length != 2:
                raise ValueError('unexpected function record')
            function = tuple(payload)
        elif tag == 0x01a10000:
            if function is None or length % 2:
                raise ValueError('invalid arc counter record')
            for j in range(0, length, 2):
                key = function + (j//2,)
                if key in values:
                    raise ValueError('duplicate arc counter')
                values[key] = payload[j] | (payload[j+1] << 32)
        elif tag not in (0xa1000000, 0xa3000000):
            raise ValueError('unrecognised GCC 3.4 record: %x' % tag)
        i += length
    if not values:
        raise ValueError('zero coverage counter denominator')
    return values


def progress_counter_keys(path, keys):
    raw = path.with_suffix('.gcno').read_bytes()
    words = struct.unpack('<%dI' % (len(raw)//4), raw)
    i, functions = 3, set()
    while i < len(words):
        tag, length = words[i:i+2]
        i += 2
        if i + length > len(words):
            raise ValueError('truncated gcno record')
        if tag == 0x01000000:
            if length < 3 or words[i+2] > length-3:
                raise ValueError('invalid gcno function name')
            name = raw[(i+3)*4:(i+3+words[i+2])*4].split(b'\0')[0]
            if name == b'_ZN14V90Demodulator8progressEPiRjPfj':
                functions.add(tuple(words[i:i+2]))
        i += length
    result = {k for k in keys if k[:2] in functions}
    if len(functions) != 1 or not result:
        raise ValueError('progress counter domain is missing or ambiguous')
    return result


def guided_case(target, out, data):
    path = out / 'V90Demodulator.gcda'
    path.unlink(missing_ok=True)
    result = target.case(data)
    return result, counters(path)


def feedback_control(out):
    a = (CORPUS / 'constructed-v90.bin').read_bytes()
    b = bytearray(a)
    b[1] = 0                       # same samples, one instead of four calls
    target = Target(out / 'guided')
    try:
        first, ca = guided_case(target, out, a)
        second, cb = guided_case(target, out, b)
        third, cc = guided_case(target, out, a)
    finally:
        target.close()
    if any(r['rc'] for r in (first, second, third)) or ca != cc or ca == cb:
        raise ValueError('counter reset/sensitivity control failed')
    print('period feedback control: %d/%d counters hit; A/B/A counters identical for A; '
          'one-call B changes %d/%d counts'
          % (sum(v > 0 for v in ca.values()), len(ca),
             sum(ca[k] != cb[k] for k in ca), len(ca)))


def explore(out, iterations, seed):
    verify_manifest(out)
    feedback_control(out)
    rng = random.Random(seed)
    queue = [p.read_bytes() for p in sorted(CORPUS.iterdir()) if p.is_file()]
    seeds = len(queue)
    if not queue or any(len(x) != SIZE for x in queue):
        raise ValueError('missing or invalid seed corpus')
    queued = set(queue)
    discoveries = out / 'corpus'
    discoveries.mkdir(exist_ok=True)
    target = Target(out / 'guided')
    replay_target = Target(out / 'replay')
    seen = set()
    denominator = set(counters(out / 'V90Demodulator.gcda'))
    checks, completed = 0, 0
    triage = []
    try:
        for index in range(seeds + iterations):
            if index < seeds:
                data = queue[index]
            else:
                data = bytearray(rng.choice(queue))
                for _ in range(rng.randint(1, 8)):
                    at = rng.randrange(SIZE)
                    data[at] = rng.randrange(256)
                data = bytes(data)
            # Preserve the current input before execution, including crashes.
            current = out / 'current.bin'
            current.write_bytes(data)
            try:
                result, counts = guided_case(target, out, data)
                failed = result['rc'] != 0
            except (RuntimeError, BrokenPipeError) as e:
                result, counts, failed = dict(log=str(e), checks=0), {}, True
            # Decide every input with the uninstrumented period binary too:
            # instrumentation can hide a difference as well as create one.
            try:
                deciding = replay_target.case(data)
            except (RuntimeError, BrokenPipeError) as e:
                deciding = dict(rc=1, checks=0, log=str(e))
            failed = failed or deciding['rc'] != 0
            checks += result['checks'] + deciding['checks']
            completed += 1
            if failed:
                digest = hashlib.sha256(data).hexdigest()[:16]
                artifact = out / ('divergence-' + digest + '.bin')
                artifact.write_bytes(data)
                replay = subprocess.run([str(out / 'replay'), str(artifact)],
                                        capture_output=True, text=True, timeout=10)
                evidence = dict(input=str(artifact), instrumented=result,
                                persistent_replay=deciding,
                                replay_exit=replay.returncode,
                                replay_log=replay.stdout + replay.stderr,
                                classification='period-replay-divergence' if replay.returncode
                                               else ('persistent-replay-divergence'
                                                     if deciding['rc'] else 'instrumentation-only'))
                artifact.with_suffix('.json').write_text(json.dumps(evidence, indent=2) + '\n')
                triage.append(evidence)
                print('fuzz finding: %s; %s' % (evidence['classification'], artifact), flush=True)
                # Neither kind is discarded or tolerated. Stop for triage.
                break
            if set(counts) != denominator:
                raise ValueError('coverage counter domain changed during run')
            hits = {k for k, v in counts.items() if v}
            if hits - seen:
                seen.update(hits)
                if data not in queued:
                    queue.append(data)
                    queued.add(data)
                (discoveries / (hashlib.sha256(data).hexdigest()[:16] + '.bin')).write_bytes(data)
            if completed % 100 == 0:
                print('fuzz: %d cases, %d checks, %d/%d counters hit, %d retained inputs'
                      % (completed, checks, len(seen), len(denominator), len(queue)), flush=True)
    finally:
        target.close()
        replay_target.close()
    progress_keys = progress_counter_keys(out / 'V90Demodulator.gcda', denominator or set())
    summary = dict(seed=seed, cases=completed, checks=checks, counter_hits=len(seen),
                   counters=len(denominator or ()), retained=len(queue), findings=len(triage),
                   progress_counters_hit=len(seen & progress_keys),
                   progress_counters=len(progress_keys),
                   scope='period-instrumented V90Demodulator TU; synthetic receiver fixture '
                         'with constructed child components, not modem reachability')
    (out / 'run.json').write_text(json.dumps(summary, indent=2) + '\n')
    print('fuzz summary: ' + json.dumps(summary), flush=True)
    return int(bool(triage))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action', choices=['build', 'controls', 'run'])
    ap.add_argument('--out', type=Path, default=DEFAULT_OUT)
    ap.add_argument('--negative-control', action='store_true')
    ap.add_argument('--iterations', type=int, default=1000)
    ap.add_argument('--seed', type=int, default=1)
    args = ap.parse_args()
    os.chdir(ROOT)
    out = args.out.resolve()
    if not out.is_relative_to(ROOT / 'build'):
        ap.error('--out must be inside this repository\'s build directory')
    out.mkdir(parents=True, exist_ok=True)
    with (out / '.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            ap.error('this output directory is busy; use a separate --out per worker')
        if args.action == 'build':
            build(out, args.negative_control)
        elif args.action == 'controls':
            controls(out)
            feedback_control(out)
        else:
            if args.iterations < 0:
                ap.error('--iterations must be nonnegative')
            return explore(out, args.iterations, args.seed)


if __name__ == '__main__':
    sys.exit(main())
