#pragma once
// MIPP utilities of the C++ Object API: printing (operator<<) and generic reductions of
// a register or of an array with any associative operation (MIPPv1 `Reduction<T, OP>`). A header of its own (not
// mipp/cpp/utils.hpp): it includes the whole functions add, mul, min, max, andb, orb and xorb.
// Generated from generator/helpers_headers/templates/mipp_obj_utils.tpl.hpp (utils_generator.py).

#include <cstddef>
#include <ostream>
#include <type_traits>

#include "mipp/cpp/utils.hpp"
#include "mipp/cpp/common.hpp"
#include "mipp/cpp/fun/add.hpp"
#include "mipp/cpp/fun/mul.hpp"
#include "mipp/cpp/fun/min.hpp"
#include "mipp/cpp/fun/max.hpp"
#include "mipp/cpp/fun/andb.hpp"
#include "mipp/cpp/fun/orb.hpp"
#include "mipp/cpp/fun/xorb.hpp"
// the functions behind operator<< and reduce: storeu, tovd, lo, hi, Vd(const T*) (loadu), Vd(T) (set1), operator[] (get)
#include "mipp/cpp/fun/get.hpp"
#include "mipp/cpp/fun/hi.hpp"
#include "mipp/cpp/fun/lo.hpp"
#include "mipp/cpp/fun/loadu.hpp"
#include "mipp/cpp/fun/set1.hpp"
#include "mipp/cpp/fun/storeu.hpp"
#include "mipp/cpp/fun/tovd.hpp"

namespace mipp
{
// "[l0, l1, l2, l3 | l4, ...]", a '|' between the 128-bit blocks; masks: 1 (active) / 0 (inactive)
template <typename T, int LMUL, ISA ISA_TYPE>
inline std::ostream& operator<<(std::ostream& os, const Vd<T, LMUL, ISA_TYPE>& r)
{
	T buf[Vd<T, LMUL, ISA_TYPE>::N()];
	storeu(buf, r);
	details::print_lanes(os, buf, Vd<T, LMUL, ISA_TYPE>::N(), false);
	return os;
}

template <typename T, int LMUL, ISA ISA_TYPE>
inline std::ostream& operator<<(std::ostream& os, const Vm<T, LMUL, ISA_TYPE>& m)
{
	T buf[Vd<T, LMUL, ISA_TYPE>::N()];
	storeu(buf, tovd(m));
	details::print_lanes(os, buf, Vd<T, LMUL, ISA_TYPE>::N(), true);
	return os;
}

// ---------------------------------------------------------------------------------------------------------
// Reductions with an associative operation: `op(Vd, Vd) -> Vd`, callable for every LMUL (a functor with
// a template operator(), or a generic lambda in C++14). Predefined operations: mipp::op::add, mul, min,
// max, andb, orb, xorb.
// ---------------------------------------------------------------------------------------------------------

// The calls are unqualified: the argument-dependent lookup also finds, when the template is instantiated, the
// functions of the registers of another ISA, whose headers are included after this one (mipp/cpp/<isa>/...).
namespace details
{
template <typename R> R op_add (const R& a, const R& b) { return add(a, b); }
template <typename R> R op_mul (const R& a, const R& b) { return mul(a, b); }
template <typename R> R op_min (const R& a, const R& b) { return min(a, b); }
template <typename R> R op_max (const R& a, const R& b) { return max(a, b); }
template <typename R> R op_andb(const R& a, const R& b) { return andb(a, b); }
template <typename R> R op_orb (const R& a, const R& b) { return orb(a, b); }
template <typename R> R op_xorb(const R& a, const R& b) { return xorb(a, b); }
} // namespace details

namespace op
{
struct add  { template <typename R> R operator()(const R& a, const R& b) const { return details::op_add(a, b); } };
struct mul  { template <typename R> R operator()(const R& a, const R& b) const { return details::op_mul(a, b); } };
struct min  { template <typename R> R operator()(const R& a, const R& b) const { return details::op_min(a, b); } };
struct max  { template <typename R> R operator()(const R& a, const R& b) const { return details::op_max(a, b); } };
struct andb { template <typename R> R operator()(const R& a, const R& b) const { return details::op_andb(a, b); } };
struct orb  { template <typename R> R operator()(const R& a, const R& b) const { return details::op_orb(a, b); } };
struct xorb { template <typename R> R operator()(const R& a, const R& b) const { return details::op_xorb(a, b); } };
} // namespace op

namespace details
{
// The register is halved (lo / hi) down to the smallest LMUL (d2 when available), then its lanes are
// folded one by one, each lane broadcast to a register (the operation only works on registers).
#if defined(MIPP_LDIV_2)
constexpr int reduce_last_lmul = -2;
#else
constexpr int reduce_last_lmul = 1;
#endif

template <typename T, int LMUL, ISA ISA_TYPE, typename OP>
inline T reduce_vd(const Vd<T, LMUL, ISA_TYPE>& r, OP op, std::true_type /* smallest LMUL */)
{
	T buf[Vd<T, LMUL, ISA_TYPE>::N()];
	storeu(buf, r);
	T acc = buf[0];
	for (std::size_t i = 1; i < Vd<T, LMUL, ISA_TYPE>::N(); i++)
		acc = op(Vd<T, LMUL, ISA_TYPE>(acc), Vd<T, LMUL, ISA_TYPE>(buf[i]))[0];
	return acc;
}

template <typename T, int LMUL, ISA ISA_TYPE, typename OP>
inline T reduce_vd(const Vd<T, LMUL, ISA_TYPE>& r, OP op, std::false_type)
{
	const Vd<T, lmul_down(LMUL), ISA_TYPE> h = op(r.lo(), r.hi());
	return reduce_vd(h, op, std::integral_constant<bool, lmul_down(LMUL) == reduce_last_lmul>());
}
} // namespace details

// op(r[0], op(r[1], ...)) in an unspecified order (the operation must be associative and commutative).
template <typename T, int LMUL, ISA ISA_TYPE, typename OP>
inline T reduce(const Vd<T, LMUL, ISA_TYPE>& r, OP op)
{
	return details::reduce_vd(r, op, std::integral_constant<bool, LMUL == details::reduce_last_lmul>());
}

// Reduction of the `n` elements of `data` (n >= 1; `data` needs no alignment), with registers of LMUL `LMUL`.
template <typename T, int LMUL = 1, ISA ISA_TYPE = DEFAULT_ISA, typename OP>
inline T reduce(const T* data, const std::size_t n, OP op)
{
	const std::size_t w = Vd<T, LMUL, ISA_TYPE>::N();
	std::size_t i = 0;
	T res = data[0];
	if (n >= w)
	{
		Vd<T, LMUL, ISA_TYPE> acc(data);
		for (i = w; i + w <= n; i += w)
			acc = op(acc, Vd<T, LMUL, ISA_TYPE>(data + i));
		res = reduce(acc, op);
	}
	else
		i = 1;
	// through pointers: with the index, GCC 13 sees an overflow in this loop once inlined with a constant n
	// (-Waggressive-loop-optimizations, a false positive: the loop does not run when n is a multiple of N)
	for (const T *p = data + i, *e = data + n; p < e; p++)
		res = op(Vd<T, 1, ISA_TYPE>(res), Vd<T, 1, ISA_TYPE>(*p))[0];
	return res;
}

} // namespace mipp
