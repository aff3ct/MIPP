#pragma once

#include <cstring>
#include <type_traits>
#include <initializer_list>
#include <stdexcept>
#include "mipp/internal/interfaces/cpp/common.hpp"

{% if fine %}
// Fine-grained obj layer: this header deliberately includes NO cpp function header.
// Vd/Vm only need the register/mask types (cpp/common.hpp). The few operations their members rely on go through the
// `details::*_op<T, LMUL>` traits below. They are only declared here and are specialised, per LMUL, by the matching
// obj atom:
//
{% for op in member_ops %}
//   {{ "%-20s"|format(op.member) }} -> mipp/obj/fun/u/m<LMUL>/{{ op.fn }}.hpp
{% endfor %}
//
// Member functions of class templates are instantiated on use only: a translation unit pays for (and must include)
// exactly the operations it uses. The traits are looked up when a member is instantiated, so there is no
// dependency on include order beyond "include the atom before using the member".
{% else %}
// Coarse obj layer: the members of Vd/Vm call the C++ Functional functions below.
{% for op in member_ops %}
#include "mipp/internal/interfaces/cpp/functions/{{ op.category }}/{{ op.fn }}.hpp"
{% endfor %}
{% endif %}

namespace mipp
{

namespace details
{
{% if fine %}
{% for op in member_ops %}
template <typename T, int LMUL> struct {{ op.trait }}
{ static_assert(sizeof(T) == 0, "{{ op.member }}: include <mipp/obj/fun/u/m<LMUL>/{{ op.fn }}.hpp> (obj {{ op.fn }} atom of this LMUL)"); };
{% endfor %}

{% endif %}
// lo / hi / combine: the LMUL of the result is the one below / above the LMUL of the argument(s)
// (m4 -> m2 -> m1 -> d2, d2 is -2)
constexpr int lmul_down(int lmul) { return lmul == 1 ? -2 : lmul / 2; }
constexpr int lmul_up(int lmul) { return lmul == -2 ? 1 : lmul * 2; }
} // namespace details

template <typename T, int LMUL = 1>
struct Vd
{
	using value_type = T;
	static constexpr int lmul = LMUL;
	mipp::vd<T, LMUL> vd;

	static constexpr int N() { return mipp::N<T, LMUL>(); }

	static inline mipp::vd<T, LMUL> from_list(std::initializer_list<T> l)
	{
		if (l.size() == 1)
			return {{ call("set1", "*l.begin()") }};
		if (l.size() != (size_t)N())
			throw std::invalid_argument("mipp::Vd: the initializer list must have 1 or N() values");
		T buf[N()];
		size_t i = 0;
		for (const T v : l)
			buf[i++] = v;
		return {{ call("loadu", "buf") }};
	}

	inline Vd() = default;
	inline Vd(mipp::vd<T, LMUL> vd0) : vd(vd0) {}
	inline Vd(const T val) : vd({{ call("set1", "val") }}) {}
	inline Vd(const T *p0) : vd({{ call("loadu", "p0") }}) {}
	// The lanes in order, {l0, l1, ...} (N() values), or a single value broadcast to every lane ({val}, as Vd(val))
	inline Vd(std::initializer_list<T> l) : vd(from_list(l)) {}

	// Implicit conversion to underlying functional SIMD register (C++ Func interop)
	inline operator mipp::vd<T, LMUL>() const { return this->vd; }
	inline Vd& operator=(const mipp::vd<T, LMUL>& vd0) { this->vd = vd0; return *this; }
	inline Vd& operator=(const T val) { this->vd = {{ call("set1", "val") }}; return *this; }

	inline T operator[](const size_t index) const { return {{ call("get", "this->vd", "index") }}; }

	// Lower / upper half (LMUL below): m2 -> m1, m1 -> d2, ... (not defined for d2)
	inline Vd<T, details::lmul_down(LMUL)> lo() const { return {{ call("lo", "this->vd") }}; }
	inline Vd<T, details::lmul_down(LMUL)> hi() const { return {{ call("hi", "this->vd") }}; }
	// Register of the LMUL above made of this register (low half) and `hi` (high half)
	inline Vd<T, details::lmul_up(LMUL)> combine(const Vd& hi) const { return {{ call("combine", "this->vd", "hi.vd") }}; }
};

template <typename T, int LMUL = 1>
struct Vm
{
	using value_type = T;
	static constexpr int lmul = LMUL;
	mipp::vm<T, LMUL> vm;

	static constexpr int N() { return mipp::N<T, LMUL>(); }

	static inline mipp::vm<T, LMUL> from_list(std::initializer_list<bool> l)
	{
		if (l.size() == 1)
			return {{ call("set1_k", "*l.begin()") }};
		if (l.size() != (size_t)N())
			throw std::invalid_argument("mipp::Vm: the initializer list must have 1 or N() values");
		bool vals[N()];
		size_t i = 0;
		for (const bool b : l)
			vals[i++] = b;
		return {{ call("set_k", "vals") }};
	}

	inline Vm() = default;
	inline Vm(mipp::vm<T, LMUL> vm0) : vm(vm0) {}
	inline Vm(const bool val) : vm({{ call("set1_k", "val") }}) {}
	inline Vm(const bool vals[mipp::N<T, LMUL>()]) : vm({{ call("set_k", "vals") }}) {}
	// The lanes in order, {b0, b1, ...} (N() values), or a single value broadcast to every lane ({b}, as Vm(b))
	inline Vm(std::initializer_list<bool> l) : vm(from_list(l)) {}
	// An int32_t array (the C API) would decay to int32_t* then silently convert to `true` through Vm(bool): forbid it
	Vm(const int32_t*) = delete;

	// Implicit conversion to underlying functional SIMD mask (C++ Func interop)
	inline operator mipp::vm<T, LMUL>() const { return this->vm; }
	inline Vm& operator=(const mipp::vm<T, LMUL>& vm0) { this->vm = vm0; return *this; }
	inline Vm& operator=(const bool val) { this->vm = {{ call("set1_k", "val") }}; return *this; }
	Vm& operator=(const int32_t*) = delete;

	inline bool operator[](const size_t index) const { return {{ call("get_k", "this->vm", "index") }}; }

	// Lower / upper half (LMUL below): m2 -> m1, m1 -> d2, ... (not defined for d2)
	inline Vm<T, details::lmul_down(LMUL)> lo() const { return {{ call("lo_k", "this->vm") }}; }
	inline Vm<T, details::lmul_down(LMUL)> hi() const { return {{ call("hi_k", "this->vm") }}; }
	// Mask of the LMUL above made of this mask (low half) and `hi` (high half)
	inline Vm<T, details::lmul_up(LMUL)> combine(const Vm& hi) const { return {{ call("combine_k", "this->vm", "hi.vm") }}; }
};

} // namespace mipp
