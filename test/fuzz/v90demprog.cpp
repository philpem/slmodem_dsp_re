/*
 * Period-compatible differential input driver for V90Demodulator::progress.
 *
 * Input: exactly 194 bytes, with no native-endian fields:
 *   byte 0: bit 0 selects V.90 (0) or V.92 (1)
 *   byte 1: low two bits select 1..4 consecutive progress calls
 *   bytes 2..193: four blocks of 48 signed 8-bit samples, divided by 128
 * Unused blocks and upper header bits are ignored.  Values are finite and
 * in [-1, 127/128].  Allocation sizes, detector configuration and initial
 * component state remain the constructed fixture's; states/events are never
 * planted from the input.  This is component fidelity, not modem reachability.
 *
 * Usage: v90demprog INPUT_FILE, or v90demprog --persistent
 * Persistent stdin contains [four-byte little-endian length][194-byte input]
 * frames.  After cleanup, each frame emits and flushes:
 *   FUZZ_RESULT <case-number> <return-code> <checks> <failures>
 * Return-code 0 means exact agreement; 1 means a differential failure.
 * The persistent driver stops at the first failure with exit 1; malformed
 * frames/files exit 2 and never count as successful differential cases.
 * Compile with PERIOD_FUZZ_GCOV when linking period libgcov: __gcov_flush
 * writes/resets coverage after each case, before its result is acknowledged.
 *
 * Including the fixture deliberately shares its complete graph, normalized
 * comparisons and destructors.  The guard omits only the normal main().
 * No modern float-tolerance setup is invoked here.
 */
#define DSPLIB_V90DEMPROG_FUZZ 1
#include "../unit/t_v90demprog.cpp"

#include <stdio.h>

#ifdef PERIOD_FUZZ_GCOV
extern "C" void __gcov_flush(void);
#endif

enum { V90_FUZZ_INPUT_SIZE = 2 + 4 * 48 };

static int
run_case(const unsigned char *input, unsigned long index)
{
	int rc = run_constructed_phase3(input);
#ifdef PERIOD_FUZZ_GCOV
	__gcov_flush();
#endif
	printf("FUZZ_RESULT %lu %d %d %d\n", index, rc,
	       diff_checks, diff_failures);
	fflush(stdout);
	return rc;
}

int
main(int argc, char **argv)
{
	unsigned char input[V90_FUZZ_INPUT_SIZE];
	unsigned long index = 0;
	FILE *fp;

	if (argc != 2) {
		fprintf(stderr, "usage: %s INPUT_FILE | --persistent\n", argv[0]);
		return 2;
	}
	if (strcmp(argv[1], "--persistent") == 0) {
		for (;;) {
			unsigned char header[4];
			unsigned long length;
			size_t got = fread(header, 1, sizeof header, stdin);
			if (got == 0 && feof(stdin))
				return 0;
			if (got != sizeof header) {
				fprintf(stderr, "fuzz: incomplete frame header\n");
				return 2;
			}
			length = (unsigned long)header[0] |
				 ((unsigned long)header[1] << 8) |
				 ((unsigned long)header[2] << 16) |
				 ((unsigned long)header[3] << 24);
			if (length != sizeof input ||
			    fread(input, 1, sizeof input, stdin) != sizeof input) {
				fprintf(stderr, "fuzz: expected a complete %u-byte input\n",
					(unsigned int)sizeof input);
				return 2;
			}
			if (run_case(input, ++index))
				return 1;
		}
	}

	fp = fopen(argv[1], "rb");
	if (!fp) {
		perror(argv[1]);
		return 2;
	}
	if (fread(input, 1, sizeof input, fp) != sizeof input ||
	    fgetc(fp) != EOF || ferror(fp)) {
		fprintf(stderr, "fuzz: input must contain exactly %u bytes\n",
			(unsigned int)sizeof input);
		fclose(fp);
		return 2;
	}
	fclose(fp);
	return run_case(input, 1);
}
