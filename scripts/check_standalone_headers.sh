#!/usr/bin/env bash
# Checks that each public header of the generated tree compiles alone.
#
# A translation unit that includes one public header and nothing else is
# compiled with '-fsyntax-only', for every header of the selected scope. A
# header that does not include what it calls only compiles after another
# header, which '<mipp.h>', '<mipp.hpp>' and the unit tests never show.
#
#   - mipp/c/fun/...     compiled in C (CC) and in C++ (CXX)
#   - mipp/cpp/fun/...   compiled in C++ (CXX)
#   - mipp/obj/fun/...   compiled in C++ (CXX)
#
# Usage: scripts/check_standalone_headers.sh [options]
#
# Options:
#   --apis LIST   comma-separated APIs to check: c, cpp, obj (default: c,cpp,obj)
#   --scope NAME  'fun': one header per function ('mipp/<api>/fun/<fn>'),
#                 'fine': 'fun' plus the headers per mask variant, per LMUL
#                 and per (variant, LMUL) pair of the fine granularity
#                 ('mipp/<api>/fun/m/m2/<fn>'),
#                 'all': 'fine' plus the headers per category
#                 ('mipp/<api>/cat/...') and the other public headers
#                 (default: fun)
#   --jobs N      number of compilations in parallel (default: number of cores)
#   --out DIR     keep the list of the failures and the logs in DIR
#                 (default: a temporary directory, deleted at the end)
#
# Environment:
#   CC, CXX      compilers, possibly with options (default: cc, c++)
#   SIMD_EXT     target flags (e.g. "-mavx2 -mfma"; default: none)
#   INCLUDE_DIR  generated headers (default: include/ at the root of the repository)
#
# Exit code: 0 when every header compiles alone, 1 when some do not, 2 on error.

set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CC="${CC:-cc}"
CXX="${CXX:-c++}"
SIMD_EXT="${SIMD_EXT:-}"
INCLUDE_DIR="${INCLUDE_DIR:-$ROOT/include}"
APIS="c,cpp,obj"
SCOPE="fun"
JOBS="$(getconf _NPROCESSORS_ONLN 2> /dev/null || echo 4)"
OUT=""

while [ $# -gt 0 ]; do
	case "$1" in
		--apis)    APIS="$2"; shift 2 ;;
		--scope)   SCOPE="$2"; shift 2 ;;
		--jobs)    JOBS="$2"; shift 2 ;;
		--out)     OUT="$2"; shift 2 ;;
		-h|--help) sed -n '2,33p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
		*)         echo "Unknown option: $1" >&2; exit 2 ;;
	esac
done

case "$SCOPE" in
	fun|fine|all) ;;
	*) echo "Unknown scope: $SCOPE" >&2; exit 2 ;;
esac
if [ ! -d "$INCLUDE_DIR/mipp" ]; then
	echo "No generated headers in '$INCLUDE_DIR' (see generator/gen_mipp_headers.py)" >&2
	exit 2
fi
INCLUDE_DIR="$(cd "$INCLUDE_DIR" && pwd)"

KEEP=true
if [ -z "$OUT" ]; then
	OUT="$(mktemp -d "${TMPDIR:-/tmp}/mipp_standalone.XXXXXX")"
	KEEP=false
fi
mkdir -p "$OUT/logs" || exit 2
OUT="$(cd "$OUT" && pwd)"
cleanup() { if [ "$KEEP" = false ]; then rm -rf "$OUT"; fi; }
trap cleanup EXIT

# list_headers <api>: the public headers of the scope, relative to INCLUDE_DIR
list_headers() {
	local api="$1"
	case "$SCOPE" in
		fun)  (cd "$INCLUDE_DIR" && find "mipp/$api/fun" -maxdepth 1 -type f \( -name '*.h' -o -name '*.hpp' \)) ;;
		fine) (cd "$INCLUDE_DIR" && find "mipp/$api/fun" -type f \( -name '*.h' -o -name '*.hpp' \)) ;;
		all)  (cd "$INCLUDE_DIR" && find "mipp/$api" -type f \( -name '*.h' -o -name '*.hpp' \)) ;;
	esac | sort
}

# One job per line of '$OUT/jobs.txt': '<language> <header>'
: > "$OUT/jobs.txt"
for api in $(echo "$APIS" | tr ',' ' '); do
	case "$api" in
		c)       langs="c c++" ;;
		cpp|obj) langs="c++" ;;
		*)       echo "Unknown API: $api" >&2; exit 2 ;;
	esac
	if [ ! -d "$INCLUDE_DIR/mipp/$api/fun" ]; then
		echo "No directory 'mipp/$api/fun' in '$INCLUDE_DIR'" >&2
		exit 2
	fi
	for lang in $langs; do
		list_headers "$api" | sed "s|^|$lang |" >> "$OUT/jobs.txt"
	done
done

# check_one <language> <header>: prints '<language> <header>' when the header does not compile alone
check_one() {
	local lang="$1" header="$2" compiler flags log
	if [ "$lang" = "c" ]; then
		compiler="$CC"
		flags="-std=c11 -Werror=implicit-function-declaration"
	else
		compiler="$CXX"
		flags="-std=c++11"
	fi
	log="$OUT/logs/$lang/$header.log"
	mkdir -p "$(dirname "$log")"
	# shellcheck disable=SC2086
	if echo "#include <$header>" | $compiler -x "$lang" $flags $SIMD_EXT -I "$INCLUDE_DIR" -fsyntax-only - > "$log" 2>&1; then
		rm -f "$log"
	else
		echo "$lang $header"
	fi
}
export -f check_one
export CC CXX SIMD_EXT INCLUDE_DIR OUT

N="$(wc -l < "$OUT/jobs.txt" | tr -d ' ')"
echo "Headers: $INCLUDE_DIR, scope: $SCOPE, APIs: $APIS"
echo "CC: $CC, CXX: $CXX, SIMD_EXT: ${SIMD_EXT:-(none)}"
echo "$N compilations, $JOBS in parallel"

if ! echo '#include <stdint.h>' | $CXX -x c++ -std=c++11 $SIMD_EXT -fsyntax-only - > "$OUT/logs/compiler.log" 2>&1; then
	KEEP=true
	echo "The compiler does not work with these flags (see $OUT/logs/compiler.log)" >&2
	exit 2
fi

tr '\n' '\0' < "$OUT/jobs.txt" |
	xargs -0 -n 1 -P "$JOBS" bash -c 'check_one $1' _ | sort > "$OUT/failures.txt"

F="$(wc -l < "$OUT/failures.txt" | tr -d ' ')"
if [ "$F" -eq 0 ]; then
	echo "Every header compiles alone."
	exit 0
fi

echo "$F of the $N compilations failed:"
while read -r lang header; do
	# first error of the log, without the path of the tree
	first="$(grep -m 1 -E 'error' "$OUT/logs/$lang/$header.log" | sed "s|$INCLUDE_DIR/||g")"
	echo "  [$lang] $header"
	echo "        $first"
done < "$OUT/failures.txt"
if [ "$KEEP" = true ]; then
	echo "List: $OUT/failures.txt, logs: $OUT/logs/"
else
	echo "(use --out DIR to keep the list of the failures and the logs)"
fi
exit 1
