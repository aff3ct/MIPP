// Tests of the members of Vd and Vm that call a function of the C++ Functional API, which the generated tests do not
// cover (they test the free functions): lo(), hi(), combine(), operator[], and the constructors and assignments from
// a pointer, a scalar or an array of bool (generator/helpers_headers/obj_generator.py, MemberOp).
// Not generated: tests/src/manual/ is kept by gen_mipp_tests.py.
#include <cstdint>
#include <memory>
#include <type_traits>
#include <vector>

#include <mipp/cpp/fun/combine.hpp>
#include <mipp/cpp/fun/combine_k.hpp>
#include <mipp/cpp/fun/get.hpp>
#include <mipp/cpp/fun/get_k.hpp>
#include <mipp/cpp/fun/hi.hpp>
#include <mipp/cpp/fun/hi_k.hpp>
#include <mipp/cpp/fun/lo.hpp>
#include <mipp/cpp/fun/lo_k.hpp>
#include <mipp/cpp/fun/loadu.hpp>
#include <mipp/cpp/fun/set1.hpp>
#include <mipp/cpp/fun/set1_k.hpp>
#include <mipp/cpp/fun/set_k.hpp>

#include <catch2/catch_template_test_macros.hpp>

// lo() and hi() of a register and of a mask of LMUL `LMUL`, and combine() of the two halves
template <typename T, int LMUL>
void check_halves()
{
	constexpr int lmul_half = LMUL == 1 ? -2 : LMUL / 2;
	const int n = mipp::N<T, LMUL>();
	std::vector<T> in(n);
	std::unique_ptr<bool[]> bits(new bool[n]);
	for (int i = 0; i < n; i++)
	{
		in[i] = static_cast<T>(i % 100 + 1);
		bits[i] = (i % 3) == 0;
	}

	const mipp::Vd<T, LMUL> v(in.data());
	const auto l = v.lo();
	const auto h = v.hi();
	static_assert(std::is_same<decltype(l), const mipp::Vd<T, lmul_half>>::value, "LMUL of Vd::lo()");
	static_assert(std::is_same<decltype(h), const mipp::Vd<T, lmul_half>>::value, "LMUL of Vd::hi()");
	REQUIRE(l.N() == n / 2);
	for (int i = 0; i < n / 2; i++)
	{
		REQUIRE(l[i] == in[i]);
		REQUIRE(h[i] == in[n / 2 + i]);
	}
	const mipp::Vd<T, LMUL> c = l.combine(h);
	for (int i = 0; i < n; i++)
		REQUIRE(c[i] == in[i]);

	const mipp::Vm<T, LMUL> m(bits.get());
	const auto ml = m.lo();
	const auto mh = m.hi();
	static_assert(std::is_same<decltype(ml), const mipp::Vm<T, lmul_half>>::value, "LMUL of Vm::lo()");
	static_assert(std::is_same<decltype(mh), const mipp::Vm<T, lmul_half>>::value, "LMUL of Vm::hi()");
	for (int i = 0; i < n / 2; i++)
	{
		REQUIRE(ml[i] == bits[i]);
		REQUIRE(mh[i] == bits[n / 2 + i]);
	}
	const mipp::Vm<T, LMUL> mc = ml.combine(mh);
	for (int i = 0; i < n; i++)
		REQUIRE(mc[i] == bits[i]);
}

// the float64 half-vectors do not exist on NEON ARMv7 (implementation_levels.md, known limitations)
#if defined(MIPP_NEON) && !defined(__aarch64__)
constexpr bool d2_64 = false;
#else
constexpr bool d2_64 = true;
#endif
template <typename T> void check_d2(std::true_type) { check_halves<T, 1>(); }
template <typename T> void check_d2(std::false_type) {}

TEMPLATE_TEST_CASE("members - lo, hi and combine", "[members]", double, float, int64_t, int32_t, int16_t, int8_t,
                   uint64_t, uint32_t, uint16_t, uint8_t)
{
	check_halves<TestType, 2>();
	check_halves<TestType, 4>();
#if defined(MIPP_LDIV_2)
	check_d2<TestType>(std::integral_constant<bool, d2_64 || !std::is_same<TestType, double>::value>());
#endif
}

TEMPLATE_TEST_CASE("members - scalar constructors and assignments", "[members]", double, float, int64_t, int32_t,
                   int16_t, int8_t, uint64_t, uint32_t, uint16_t, uint8_t)
{
	const int n = mipp::N<TestType>();

	mipp::Vd<TestType> v(static_cast<TestType>(3));
	for (int i = 0; i < n; i++)
		REQUIRE(v[i] == static_cast<TestType>(3));
	v = static_cast<TestType>(5);
	for (int i = 0; i < n; i++)
		REQUIRE(v[i] == static_cast<TestType>(5));

	mipp::Vm<TestType> m(true);
	for (int i = 0; i < n; i++)
		REQUIRE(m[i]);
	m = false;
	for (int i = 0; i < n; i++)
		REQUIRE(!m[i]);
}
