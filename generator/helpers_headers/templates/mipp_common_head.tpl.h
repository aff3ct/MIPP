#define MIPP

#include <stdint.h>
#include <float.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if defined(__cplusplus)
#include <stdexcept>
#include <string>
namespace mipp {
    class stub_exception : public std::runtime_error {
    public:
        explicit stub_exception(const std::string& msg) : std::runtime_error(msg) {}
        explicit stub_exception(const char* msg) : std::runtime_error(msg) {}
    };
}
#define MIPP_PANIC_STUB(msg) throw mipp::stub_exception(msg)
#else
#define MIPP_PANIC_STUB(msg) do { printf("%s\n", msg); exit(-1); } while(0)
#endif

// Number of bytes copied between a register of an ISA and the arrays of the scalar fallback (Level 3): the smaller
// of the two sizes. A half-vector can be a full register (RVV with MIPP_RVV_LDIV_VL or MIPP_RVV_LDIV_HYBRID, index
// of a gather on SSE / NEON / SVE): only its lanes are copied.
#define MIPP_MIN_SIZEOF(a, b) (sizeof(a) < sizeof(b) ? sizeof(a) : sizeof(b))

// Inlining forced on the functions whose integer argument can be an immediate (registry "imm": slide, get, insert,
// the shifts...): the constant reaches the dispatch on its values only through the inlining of every function of the
// chain, and the dispatch makes them too big for the inliner of GCC in large translation units. Define it as
// `inline` before including MIPP to let the compiler choose.
#ifndef MIPP_FORCE_INLINE
	#if defined(_MSC_VER) && !defined(__clang__)
		#define MIPP_FORCE_INLINE __forceinline
	#elif defined(__GNUC__) || defined(__clang__)
		#define MIPP_FORCE_INLINE inline __attribute__((always_inline))
	#else
		#define MIPP_FORCE_INLINE inline
	#endif
#endif

// Size in bytes of the smallest memory page of the machines that run the program: the emulations of loadu_ff and of
// loadu_strided read up to the end of the page of an accessible element, which cannot fault. 4096 by default, the
// smallest page of the targets; a larger value (-DMIPP_PAGE_SIZE=16384 on Apple Silicon) makes these emulations stop
// less often, but a program built with it faults on a machine with smaller pages. It must be a power of two.
#ifndef MIPP_PAGE_SIZE
	#define MIPP_PAGE_SIZE 4096
#endif
#if (MIPP_PAGE_SIZE) <= 0 || ((MIPP_PAGE_SIZE) & ((MIPP_PAGE_SIZE) - 1)) != 0
	#error "MIPP_PAGE_SIZE must be a power of two"
#endif
