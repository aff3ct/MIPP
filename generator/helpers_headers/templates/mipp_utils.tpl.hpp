#pragma once
// MIPP utilities of the C++ Functional API: aligned memory (malloc, allocator, vector) and printing of the
// registers.
// Generated from generator/helpers_headers/templates/mipp_utils.tpl.hpp (utils_generator.py).

#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <limits>
#include <new>
#include <ostream>
#include <iostream>
#include <vector>

#include "mipp/c/utils.h"
#include "mipp/internal/interfaces/cpp/common.hpp"
#include "mipp/cpp/fun/storeu.hpp"
#include "mipp/cpp/fun/tovd.hpp"

namespace mipp
{
// ---------------------------------------------------------------------------------------------------------
// Aligned memory (the size of a register of the ISA)
//
// Every utility takes the ISA as a template parameter (the target by default): its symbol then names the ISA,
// and two translation units built for different targets and linked together keep the version of each.
// ---------------------------------------------------------------------------------------------------------

template <ISA ISA_TYPE = DEFAULT_ISA>
constexpr std::size_t required_alignment() { return req_alignment<ISA_TYPE>(); }

namespace details
{
// `bytes` bytes aligned on `a` (a power of two), the size rounded up to a multiple of `a` (see mipp_malloc)
inline void* aligned_malloc(const std::size_t bytes, const std::size_t a)
{
	const std::size_t sz = bytes ? (bytes + a - 1) / a * a : a;
#if defined(_MSC_VER)
	return _aligned_malloc(sz, a);
#elif __cplusplus < 201703L
	void* p = nullptr;
	return posix_memalign(&p, a, sz) == 0 ? p : nullptr;
#else
	return std::aligned_alloc(a, sz);
#endif
}
} // namespace details

// `n` elements of type T, aligned for the aligned loads and stores of the ISA; nullptr on failure. Release with
// mipp::free.
template <typename T, ISA ISA_TYPE = DEFAULT_ISA>
inline T* malloc(const std::size_t n)
{
	return static_cast<T*>(details::aligned_malloc(n * sizeof(T), required_alignment<ISA_TYPE>()));
}

template <ISA ISA_TYPE = DEFAULT_ISA>
inline void free(void* p) { mipp_free(p); }

template <ISA ISA_TYPE = DEFAULT_ISA>
inline bool is_aligned(const void* p)
{
	return reinterpret_cast<std::uintptr_t>(p) % required_alignment<ISA_TYPE>() == 0;
}

// Prefetch of the cache line of `p` before a read / a write, and ordering of the non-temporal stores (mipp::storent)
// before the stores that follow (see mipp_prefetch, mipp_prefetchw and mipp_storent_fence).
template <ISA ISA_TYPE = DEFAULT_ISA>
inline void prefetch(const void* p) { mipp_prefetch(p); }

template <ISA ISA_TYPE = DEFAULT_ISA>
inline void prefetchw(const void* p) { mipp_prefetchw(p); }

template <ISA ISA_TYPE = DEFAULT_ISA>
inline void storent_fence() { mipp_storent_fence(); }

// Prints the target to stdout: OS, compiler, active SIMD extension and size of the registers (see mipp_info).
template <ISA ISA_TYPE = DEFAULT_ISA>
inline void info() { mipp_info(); }

// Standard allocator that aligns the storage on the registers of the ISA (e.g. for std::vector, see mipp::vector).
template <typename T, ISA ISA_TYPE = DEFAULT_ISA>
struct allocator
{
	using value_type = T;
	template <typename U> struct rebind { using other = allocator<U, ISA_TYPE>; };

	allocator() noexcept {}
	template <typename U> allocator(const allocator<U, ISA_TYPE>&) noexcept {}

	T* allocate(const std::size_t n)
	{
		if (n > std::numeric_limits<std::size_t>::max() / sizeof(T))
			throw std::bad_alloc();
		T* p = mipp::malloc<T, ISA_TYPE>(n);
		if (p == nullptr)
			throw std::bad_alloc();
		return p;
	}
	void deallocate(T* p, std::size_t) noexcept { mipp::free<ISA_TYPE>(p); }
};

template <typename T, typename U, ISA ISA_TYPE>
inline bool operator==(const allocator<T, ISA_TYPE>&, const allocator<U, ISA_TYPE>&) noexcept { return true; }
template <typename T, typename U, ISA ISA_TYPE>
inline bool operator!=(const allocator<T, ISA_TYPE>&, const allocator<U, ISA_TYPE>&) noexcept { return false; }

// std::vector whose data() is aligned for mipp::load / mipp::store on the ISA.
template <typename T, ISA ISA_TYPE = DEFAULT_ISA>
using vector = std::vector<T, allocator<T, ISA_TYPE>>;

// ---------------------------------------------------------------------------------------------------------
// Printing: "[l0, l1, l2, l3 | l4, ...]", a '|' between the 128-bit blocks
// ---------------------------------------------------------------------------------------------------------

namespace details
{
template <typename T>
inline void print_lanes(std::ostream& os, const T* p, const std::size_t n, const bool is_mask)
{
	// the 8-bit integers are printed as numbers, not as characters
	using P = typename std::conditional<(sizeof(T) == 1), int, T>::type;
	const std::size_t per_block = 16 / sizeof(T);
	os << '[';
	for (std::size_t i = 0; i < n; i++)
	{
		if (i)
			os << ((i % per_block) ? ", " : " | ");
		if (is_mask)
			os << (p[i] != 0 ? 1 : 0);
		else
			os << static_cast<P>(p[i]);
	}
	os << ']';
}
} // namespace details

// The datatype and the LMUL of a register of the Functional API cannot be deduced: give them,
// e.g. mipp::dump<float, 2>(r). The Object API has operator<< (mipp/obj/utils.hpp).
template <typename T, int LMUL = 1, ISA ISA_TYPE = DEFAULT_ISA>
inline std::ostream& dump(const vd<T, LMUL, ISA_TYPE>& r, std::ostream& os = std::cout)
{
	T buf[N<T, LMUL, ISA_TYPE>()];
	mipp::storeu(buf, r);
	details::print_lanes(os, buf, N<T, LMUL, ISA_TYPE>(), false);
	return os << '\n';
}

template <typename T, int LMUL = 1, ISA ISA_TYPE = DEFAULT_ISA>
inline std::ostream& dump_k(const vm<T, LMUL, ISA_TYPE>& m, std::ostream& os = std::cout)
{
	T buf[N<T, LMUL, ISA_TYPE>()];
	mipp::storeu(buf, mipp::tovd(m));
	details::print_lanes(os, buf, N<T, LMUL, ISA_TYPE>(), true);
	return os << '\n';
}

} // namespace mipp

