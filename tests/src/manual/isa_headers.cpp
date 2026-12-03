// Tests of the public headers of an ISA that is not the target (mipp/{c,cpp,obj}/<isa>/...): the scalar ISA, on every
// target, and the ISAs that the target is built on (SSE and AVX on AVX-512, SSE on AVX, NEON on SVE). The headers of
// the scalar ISA are always generated; the ones of the other ISAs only with `gen_mipp_headers.py --multi-isa-headers`,
// which defines MIPP_MULTI_ISA_HEADERS: their tests are compiled when it is defined. On AVX-512 and AVX the
// half-vectors are the registers of the ISA below: their functions are the same, and the functions that return the
// LMUL above (combine, wcvt, gather with indices half as wide as the data) give a register of the target.
// Not generated: tests/src/manual/ is kept by gen_mipp_tests.py.
#include <cstdint>
#include <type_traits>
#include <vector>

#include <mipp_obj.hpp>

// the scalar ISA, whatever the target
#include <mipp/c/scalar/fun/add.h>
#include <mipp/c/scalar/fun/loadu.h>
#include <mipp/c/scalar/fun/storeu.h>
#include <mipp/cpp/scalar/fun/add.hpp>
#include <mipp/cpp/scalar/fun/loadu.hpp>
#include <mipp/cpp/scalar/fun/storeu.hpp>
#include <mipp/obj/scalar/fun/add.hpp>
#include <mipp/obj/scalar/fun/get.hpp>
#include <mipp/obj/scalar/fun/loadu.hpp>
#include <mipp/obj/scalar/fun/set1.hpp>
#include <mipp/obj/scalar/fun/storeu.hpp>

// the ISA that the target is built on
#if defined(MIPP_MULTI_ISA_HEADERS)
#if defined(MIPP_AVX512)
#define MIPP_TEST_SUB_ISA AVX
#include <mipp/cpp/avx/fun/add.hpp>
#include <mipp/cpp/avx/fun/combine.hpp>
#include <mipp/cpp/avx/fun/gather.hpp>
#include <mipp/cpp/avx/fun/loadu.hpp>
#include <mipp/cpp/avx/fun/storeu.hpp>
#include <mipp/cpp/avx/fun/wcvt.hpp>
#include <mipp/obj/avx/fun/add.hpp>
#include <mipp/obj/avx/fun/combine.hpp>
#include <mipp/obj/avx/fun/gather.hpp>
#include <mipp/obj/avx/fun/get.hpp>
#include <mipp/obj/avx/fun/loadu.hpp>
#include <mipp/obj/avx/fun/set1.hpp>
#include <mipp/obj/avx/fun/storeu.hpp>
#include <mipp/obj/avx/fun/wcvt.hpp>
#elif defined(MIPP_AVX)
#define MIPP_TEST_SUB_ISA SSE
#include <mipp/cpp/sse/fun/add.hpp>
#include <mipp/cpp/sse/fun/combine.hpp>
#include <mipp/cpp/sse/fun/gather.hpp>
#include <mipp/cpp/sse/fun/loadu.hpp>
#include <mipp/cpp/sse/fun/storeu.hpp>
#include <mipp/cpp/sse/fun/wcvt.hpp>
#include <mipp/obj/sse/fun/add.hpp>
#include <mipp/obj/sse/fun/combine.hpp>
#include <mipp/obj/sse/fun/gather.hpp>
#include <mipp/obj/sse/fun/get.hpp>
#include <mipp/obj/sse/fun/loadu.hpp>
#include <mipp/obj/sse/fun/set1.hpp>
#include <mipp/obj/sse/fun/storeu.hpp>
#include <mipp/obj/sse/fun/wcvt.hpp>
#elif defined(MIPP_SVE)
#include <mipp/cpp/neon/fun/add.hpp>
#include <mipp/cpp/neon/fun/loadu.hpp>
#include <mipp/cpp/neon/fun/storeu.hpp>
#include <mipp/obj/neon/fun/add.hpp>
#include <mipp/obj/neon/fun/get.hpp>
#include <mipp/obj/neon/fun/loadu.hpp>
#include <mipp/obj/neon/fun/set1.hpp>
#include <mipp/obj/neon/fun/storeu.hpp>
#endif
#endif

#include <catch2/catch_test_macros.hpp>

// loadu, add and storeu on the registers of the ISA `I`
template <mipp::ISA I>
void check_add()
{
	const int n = mipp::N<float, 1, I>();
	std::vector<float> a(n), b(n), r(n);
	for (int i = 0; i < n; i++)
	{
		a[i] = static_cast<float>(i) - 2.f;
		b[i] = static_cast<float>(3 * i % 7);
	}
	const mipp::vd<float, 1, I> va = mipp::loadu<float, 1, I>(a.data());
	const mipp::vd<float, 1, I> vb = mipp::loadu<float, 1, I>(b.data());
	mipp::storeu(r.data(), mipp::add(va, vb));
	for (int i = 0; i < n; i++)
		REQUIRE(r[i] == a[i] + b[i]);

	// C++ Object API: Vd<T, LMUL, ISA> (constructor from a pointer, loadu_obj, operators, storeu, operator[])
	const mipp::Vd<float, 1, I> oa(a.data());
	const mipp::Vd<float, 1, I> ob = mipp::loadu_obj<float, 1, I>(b.data());
	const mipp::Vd<float, 1, I> oc = oa + ob;
	const mipp::Vd<float, 1, I> od = oa + 1.f;
	mipp::storeu(r.data(), oc);
	for (int i = 0; i < n; i++)
	{
		REQUIRE(r[i] == a[i] + b[i]);
		REQUIRE(oc[i] == r[i]);
		REQUIRE(od[i] == a[i] + 1.f);
	}
}

TEST_CASE("isa headers - scalar ISA", "[isa_headers]")
{
	check_add<mipp::SCALAR>();

	// C API: the functions are named after their ISA
	const int n = mipp::N<float, 1, mipp::SCALAR>();
	std::vector<float> a(n, 1.5f), r(n);
	const vd_scalar_float32_m1_t va = mipp_scalar_loadu_float32_m1(a.data());
	mipp_scalar_storeu_float32_m1(r.data(), mipp_scalar_add_float32_m1(va, va));
	for (int i = 0; i < n; i++)
		REQUIRE(r[i] == 3.f);
}

#if defined(MIPP_SVE) && defined(MIPP_MULTI_ISA_HEADERS)
TEST_CASE("isa headers - NEON on SVE", "[isa_headers]")
{
	check_add<mipp::NEON>();
}
#endif

#if defined(MIPP_TEST_SUB_ISA)
TEST_CASE("isa headers - half-vectors and ISA below", "[isa_headers]")
{
	using namespace mipp;
	constexpr ISA SUB = MIPP_TEST_SUB_ISA;
	check_add<SUB>();

	// the half-vector of the target is the register of the ISA below
	static_assert((std::is_same<vd<float, -2>, vd<float, 1, SUB>>::value), "type of the half-vectors");

	const int n = N<float>();
	std::vector<float> in(n), out(n);
	for (int i = 0; i < n; i++)
		in[i] = static_cast<float>(i + 1);
	const vd<float> v = loadu<float>(in.data());

	// the functions of the half-vectors are the ones of the ISA below
	const vd<float, 1, SUB> l = lo(v), h = hi(v);
	const vd<float, -2> s = add(l, h);
	storeu(out.data(), s);
	for (int i = 0; i < n / 2; i++)
		REQUIRE(out[i] == in[i] + in[n / 2 + i]);

	// combine of two registers of the ISA below: a register of the target
	const vd<float, 1, SUB> a = loadu<float, 1, SUB>(in.data());
	const vd<float, 1, SUB> b = loadu<float, 1, SUB>(in.data() + n / 2);
	static_assert((std::is_same<decltype(combine(a, b)), vd<float>>::value), "combine gives a register of the target");
	storeu(out.data(), combine(a, b));
	for (int i = 0; i < n; i++)
		REQUIRE(out[i] == in[i]);

	// wcvt of a register of the ISA below: a register of the target
	const int n64 = N<int64_t>();
	std::vector<int32_t> iin(n64);
	std::vector<int64_t> iout(n64);
	for (int i = 0; i < n64; i++)
		iin[i] = -3 * i;
	const vd<int32_t, 1, SUB> wi = loadu<int32_t, 1, SUB>(iin.data());
	static_assert((std::is_same<decltype(wcvt_int64(wi)), vd<int64_t>>::value), "wcvt gives a register of the target");
	storeu(iout.data(), wcvt_int64(wi));
	for (int i = 0; i < n64; i++)
		REQUIRE(iout[i] == static_cast<int64_t>(iin[i]));

	// gather of 64-bit lanes with 32-bit indices in a register of the ISA below: a register of the target
	const int nd = N<double>();
	std::vector<double> din(4 * nd), dout(nd);
	std::vector<uint32_t> idx(nd);
	for (int i = 0; i < 4 * nd; i++)
		din[i] = 0.5 * i;
	for (int i = 0; i < nd; i++)
		idx[i] = static_cast<uint32_t>(2 * (nd - i));
	const vd<uint32_t, 1, SUB> vi = loadu<uint32_t, 1, SUB>(idx.data());
	static_assert((std::is_same<decltype(gather(din.data(), vi)), vd<double>>::value), "gather gives a register of the target");
	storeu(dout.data(), gather(din.data(), vi));
	for (int i = 0; i < nd; i++)
		REQUIRE(dout[i] == din[idx[i]]);

	// C++ Object API: the half-vector of the target (Vd<T, -2>) and the register of the ISA below (Vd<T, 1, SUB>)
	// are two classes on the same register; the functions that return the LMUL above give the class of the target
	const Vd<float> ov(in.data());
	const Vd<float, -2> ol = ov.lo(), oh = ov.hi();
	const Vd<float, 1, SUB> oa(ol.vd), ob(oh.vd);
	static_assert((std::is_same<decltype(combine(oa, ob)), Vd<float>>::value), "combine gives a register of the target");
	static_assert((std::is_same<decltype(oa.combine(ob)), Vd<float>>::value), "Vd::combine gives a register of the target");
	const Vd<float> oc = combine(oa, ob), om = oa.combine(ob);
	for (int i = 0; i < n; i++)
	{
		REQUIRE(oc[i] == in[i]);
		REQUIRE(om[i] == in[i]);
	}
	const Vd<int32_t, 1, SUB> owi(iin.data());
	static_assert((std::is_same<decltype(wcvt<int64_t>(owi)), Vd<int64_t>>::value), "wcvt gives a register of the target");
	const Vd<int64_t> ow = wcvt<int64_t>(owi);
	for (int i = 0; i < n64; i++)
		REQUIRE(ow[i] == static_cast<int64_t>(iin[i]));
	const Vd<uint32_t, 1, SUB> ovi(idx.data());
	static_assert((std::is_same<decltype(gather(din.data(), ovi)), Vd<double>>::value), "gather gives a register of the target");
	const Vd<double> og = gather(din.data(), ovi);
	for (int i = 0; i < nd; i++)
		REQUIRE(og[i] == din[idx[i]]);
}
#endif
