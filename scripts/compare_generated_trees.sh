#!/usr/bin/env bash
# Compares the trees written by the generator for two states of the repository.
#
# Each state is checked out in a temporary Git worktree, where the headers
# ('include/') are generated in both granularities and the unit tests
# ('tests/src/') once, and with --docs the generated pages and data of the
# documentation ('docs/'). The two results are then compared byte for byte
# ('diff -r'). The working copy, its 'include/', its 'tests/src/' and its
# 'docs/' are never touched: this is the acceptance test of a refactoring of
# the generator that must not change its output.
#
# Usage: scripts/compare_generated_trees.sh [options] [BEFORE [AFTER]]
#
#   BEFORE  Git revision of the reference (default: HEAD)
#   AFTER   Git revision to compare with it, or 'WORKTREE' for the files of
#           'generator/' as they are in the working copy, committed or not
#           (default: WORKTREE)
#
# Options:
#   --granularity LIST  comma-separated granularities to generate
#                       (default: coarse,fine)
#   --simd-ext LIST     value given to '--simd-ext' (default: all)
#   --no-tests          do not generate nor compare the unit tests
#   --docs              also generate and compare 'docs/' (gen_mipp_docs.py,
#                       from the headers of the fine granularity)
#   --out DIR           keep the generated trees and the logs in DIR
#                       (default: a temporary directory, deleted at the end)
#   --stat              only print the number of differing files per directory
#
# Environment:
#   PYTHON  interpreter that has the requirements of the generator
#           (default: .venv/bin/python3 of the repository if it exists, else python3)
#
# Exit code: 0 when the trees are identical, 1 when they differ, 2 on error.

set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BEFORE=""
AFTER=""
GRANULARITIES="coarse,fine"
SIMD_EXT="all"
DO_TESTS=true
DO_DOCS=false
OUT=""
STAT_ONLY=false

while [ $# -gt 0 ]; do
	case "$1" in
		--granularity) GRANULARITIES="$2"; shift 2 ;;
		--simd-ext)    SIMD_EXT="$2"; shift 2 ;;
		--no-tests)    DO_TESTS=false; shift ;;
		--docs)        DO_DOCS=true; shift ;;
		--out)         OUT="$2"; shift 2 ;;
		--stat)        STAT_ONLY=true; shift ;;
		-h|--help)     sed -n '2,34p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
		-*)            echo "Unknown option: $1" >&2; exit 2 ;;
		*)
			if [ -z "$BEFORE" ]; then BEFORE="$1"
			elif [ -z "$AFTER" ]; then AFTER="$1"
			else echo "Too many arguments: $1" >&2; exit 2
			fi
			shift ;;
	esac
done
BEFORE="${BEFORE:-HEAD}"
AFTER="${AFTER:-WORKTREE}"

if [ -z "${PYTHON:-}" ]; then
	if [ -x "$ROOT/.venv/bin/python3" ]; then PYTHON="$ROOT/.venv/bin/python3"; else PYTHON="python3"; fi
fi

KEEP=true
if [ -z "$OUT" ]; then
	OUT="$(mktemp -d "${TMPDIR:-/tmp}/mipp_compare.XXXXXX")"
	KEEP=false
fi
mkdir -p "$OUT" || exit 2
OUT="$(cd "$OUT" && pwd)"

WORKTREES=""
cleanup() {
	for wt in $WORKTREES; do
		git -C "$ROOT" worktree remove --force "$wt" > /dev/null 2>&1
	done
	if [ "$KEEP" = false ]; then rm -rf "$OUT"; fi
}
trap cleanup EXIT

# checkout <side> <revision>: creates the worktree '$OUT/wt_<side>'.
checkout() {
	local side="$1" rev="$2" wt="$OUT/wt_$1"
	local base="$rev"
	if [ "$rev" = "WORKTREE" ]; then base="HEAD"; fi
	rm -rf "$wt"
	if ! git -C "$ROOT" worktree add --detach "$wt" "$base" > "$OUT/$side.checkout.log" 2>&1; then
		echo "Cannot check out '$rev' (see $OUT/$side.checkout.log)" >&2
		return 1
	fi
	WORKTREES="$WORKTREES $wt"
	if [ "$rev" = "WORKTREE" ]; then
		# The generator only reads 'generator/': copy it as it is in the working
		# copy, without the files that Git ignores.
		rm -rf "$wt/generator"
		mkdir -p "$wt/generator"
		(cd "$ROOT" && git ls-files -z --cached --others --exclude-standard -- generator) |
			(cd "$ROOT" && while IFS= read -r -d '' f; do
				if [ -e "$f" ]; then
					mkdir -p "$wt/$(dirname "$f")" && cp -p "$f" "$wt/$f"
				fi
			done)
	fi
}

# generate <side>: fills '$OUT/<side>/<granularity>/include' and '$OUT/<side>/tests_src'.
generate() {
	local side="$1" wt="$OUT/wt_$1" g
	mkdir -p "$OUT/$side"
	for g in $(echo "$GRANULARITIES" | tr ',' ' '); do
		if ! (cd "$wt/generator" && PYTHONDONTWRITEBYTECODE=1 "$PYTHON" gen_mipp_headers.py \
				--simd-ext "$SIMD_EXT" --granularity "$g") > "$OUT/$side.headers.$g.log" 2>&1; then
			echo "[$side] gen_mipp_headers.py --granularity $g failed (see $OUT/$side.headers.$g.log)" >&2
			return 1
		fi
		rm -rf "$OUT/$side/$g"
		mkdir -p "$OUT/$side/$g"
		if [ "$DO_DOCS" = true ] && [ "$g" = fine ]; then
			# the documentation reads the headers of the fine granularity
			if ! (cd "$wt/generator" && PYTHONDONTWRITEBYTECODE=1 "$PYTHON" gen_mipp_docs.py) \
					> "$OUT/$side.docs.log" 2>&1; then
				echo "[$side] gen_mipp_docs.py failed (see $OUT/$side.docs.log)" >&2
				return 1
			fi
			rm -rf "$OUT/$side/docs"
			mv "$wt/docs" "$OUT/$side/docs"
		fi
		mv "$wt/include" "$OUT/$side/$g/include"
	done
	if [ "$DO_TESTS" = true ]; then
		if ! (cd "$wt/generator" && PYTHONDONTWRITEBYTECODE=1 "$PYTHON" gen_mipp_tests.py) \
				> "$OUT/$side.tests.log" 2>&1; then
			echo "[$side] gen_mipp_tests.py failed (see $OUT/$side.tests.log)" >&2
			return 1
		fi
		rm -rf "$OUT/$side/tests_src"
		mv "$wt/tests/src" "$OUT/$side/tests_src"
	fi
}

echo "Before: $BEFORE ($(git -C "$ROOT" rev-parse --short "$BEFORE" 2> /dev/null))"
if [ "$AFTER" = "WORKTREE" ]; then
	echo "After:  generator/ of the working copy"
else
	echo "After:  $AFTER ($(git -C "$ROOT" rev-parse --short "$AFTER" 2> /dev/null))"
fi
echo "Granularities: $GRANULARITIES, ISAs: $SIMD_EXT, tests: $DO_TESTS, docs: $DO_DOCS"
case ",$GRANULARITIES," in
	*,fine,*) ;;
	*) if [ "$DO_DOCS" = true ]; then echo "--docs needs the fine granularity" >&2; exit 2; fi ;;
esac

checkout before "$BEFORE" || { KEEP=true; exit 2; }
checkout after "$AFTER" || { KEEP=true; exit 2; }

generate before & PID_BEFORE=$!
generate after & PID_AFTER=$!
FAILED=false
wait "$PID_BEFORE" || FAILED=true
wait "$PID_AFTER" || FAILED=true
if [ "$FAILED" = true ]; then
	KEEP=true
	echo "Generation failed, the logs are kept in $OUT" >&2
	exit 2
fi

for side in before after; do
	echo "$side: $(find "$OUT/$side" -type f | wc -l | tr -d ' ') files"
done

diff -rq "$OUT/before" "$OUT/after" > "$OUT/diff.names" 2>&1
STATUS=$?
if [ "$STATUS" -eq 0 ]; then
	echo "Identical trees."
	exit 0
fi
if [ "$STATUS" -ne 1 ]; then
	KEEP=true
	echo "diff failed (see $OUT/diff.names)" >&2
	exit 2
fi

N="$(wc -l < "$OUT/diff.names" | tr -d ' ')"
echo "The trees differ: $N entries."
# Number of differing entries per directory, three levels below the granularity.
sed -e "s|^Files $OUT/before/||" -e "s|^Only in $OUT/before/||" -e "s|^Only in $OUT/after/||" "$OUT/diff.names" |
	awk '{ split($1, p, "/"); k = p[1]; for (i = 2; i <= 5 && i in p; i++) k = k "/" p[i]; n[k]++ }
	     END { for (k in n) printf "%7d  %s\n", n[k], k }' | sort -k2
if [ "$STAT_ONLY" = false ]; then
	diff -r "$OUT/before" "$OUT/after" > "$OUT/diff.full" 2>&1
	if [ "$KEEP" = true ]; then
		echo "Full diff: $OUT/diff.full"
	else
		head -n 200 "$OUT/diff.full"
		echo "(first 200 lines; use --out DIR to keep the trees and the full diff)"
	fi
fi
exit 1
