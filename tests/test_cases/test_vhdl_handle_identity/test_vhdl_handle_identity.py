# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
"""Handles to the same VHDL object must be the same Python object.

VHDL basic identifiers are case insensitive, extended identifiers are not.
Every way of reaching an object (lookup by name in any spelling, iteration of
the parent) must yield the same handle, while distinct objects must stay
distinct. A lookup by name gives exactly the named object or none (KeyError),
never another object.

The tests share one ``dut`` and are order dependent: the tests before
``handle_identity_survives_discovery`` (stage 1) must run before anything
iterates the toplevel, also through the GPI, so that lookups reach the
simulator instead of the cache filled by iteration, and objects get the
spelling they are first looked up with; that test checks that their handles
stay the same after it, and the tests of stage 2 check the design after it.
The spellings used after the design has been iterated are not used before, so
that they are looked up in the simulator too.
"""

from __future__ import annotations

import re
from typing import Any, Callable

import pytest

import cocotb
from cocotb.handle import (
    GPIDiscovery,
    HierarchyArrayObject,
    HierarchyObject,
    _make_sim_object,
)

SIM_NAME = cocotb.SIM_NAME.lower()
IS_GHDL = SIM_NAME.startswith("ghdl")
IS_NVC = SIM_NAME.startswith("nvc")
IS_RIVIERA = SIM_NAME.startswith("riviera")

Spelling = tuple[str, tuple[str, ...], tuple[str, ...]]

# (path as written in the source,
#  other spellings used before iterating the design,
#  other spellings used only after iterating the design)
SPELLINGS: list[Spelling] = [
    ("data_in", ("DATA_IN", "Data_In"), ("data_IN",)),
    ("Mixed_Case", ("mixed_case", "MIXED_CASE"), ("mIXED_cASE",)),
    ("u_sub", ("U_SUB", "U_Sub"), ("u_SUB",)),
    ("u_sub.sub_sig", ("U_SUB.SUB_SIG", "u_sub.Sub_Sig"), ("U_sUB.sub_SIG",)),
]
# GHDL is unable to access record types (gh-2591)
if not IS_GHDL:
    SPELLINGS.append(
        (
            "rec_sig.field_a",
            ("REC_SIG.FIELD_A", "Rec_Sig.Field_A"),
            ("rec_SIG.field_A",),
        )
    )
SPELLINGS.append(("gen", ("GEN", "Gen"), ("gEN",)))  # the generate pseudo-region
# GHDL is unable to access signals in generate loops (gh-2594)
if not IS_GHDL:
    SPELLINGS.append(
        ("gen[0].g_sig", ("GEN[0].G_SIG", "Gen[0].G_Sig"), ("gEn[0].g_SIG",))
    )

# Extended identifiers in the toplevel and the value each one has.
EXTENDED = {
    "\\Ext_Sig\\": 0x1,
    "\\ext_sig\\": 0x2,  # differs only in case
    "\\Back\\\\Slash\\": 0x3,  # with a backslash (written twice) in it
    "\\back\\\\slash\\": 0x4,
    "\\Back\\\\slash\\": 0x5,  # differs only after the backslash
    "\\p\\\\q\\": 0x6,  # the characters p\q
    "\\p\\\\\\\\q\\": 0x7,  # the characters p\\q
    "\\a:b\\": 0xD,  # with a ':' in it
    "\\X_Rec\\\\.\\\\f\\": 0x9,  # \X_Rec\.\f\ with a backslash written once
}
# The same in Plain_Blk.
PLAIN_BLK = {"\\foo\\": 0x8, "\\FOO\\": 0x9}
# Extended identifiers that do not exist in this case.
OTHER_CASE = ["\\EXT_SIG\\", "\\BACK\\\\SLASH\\", "\\Back\\\\SLASH\\", "\\Foo\\"]
# Not names of any object: a backslash in an extended identifier is written
# twice (\p\q\ would be the identifier \p\ followed by q\).
NOT_SOURCE_NAMES = ["\\p\\q\\", "\\A\\B\\", "\\G\\X\\", "\\R\\x\\"]
# Blocks in Twins whose extended names differ only in case, and the value of
# B_Sig, of br.field_b and of T_Sig in the generate tg in each.
TWIN_REGIONS = {"\\Blk\\": 0xA, "\\BLK\\": 0xB, "\\blk\\": 0xC}
# Records with a basic and an extended name, and the value of each of their
# fields, which have extended names.
EXT_RECORDS = {
    "rx": {"\\f\\": 0x1, "\\g\\\\h\\": 0x2, "\\g\\\\\\\\h\\": 0x3, "\\f.x\\": 0x4},
    "\\X_Rec\\": {
        "\\f\\": 0x5,
        "\\g\\\\h\\": 0x6,
        "\\g\\\\\\\\h\\": 0x7,
        "\\f.x\\": 0x8,
    },
}
# Records whose names differ only in the number of backslashes, and the value
# of field_a and field_b in each.
BACKSLASH_RECORDS = {
    "\\R\\\\x\\": {"field_a": 0, "field_b": 0x1},
    "\\R\\\\\\\\x\\": {"field_a": 1, "field_b": 0x2},
}
# Two-dimensional arrays with extended names, and the values of their elements.
ARRAYS_2D = {
    "\\A\\\\B\\": [[0, 1], [1, 0]],
    "\\C\\\\D\\\\)\\": [[0, 1, 0], [1, 0, 1]],
}
# Records with a short basic name, a long extended name and a backslash in the
# name, and one in another record, with two-dimensional fields with a basic and
# an extended name, and the values of their elements.
RECORDS_2D = {
    "r": {
        "m": [[0, 1, 0], [1, 0, 1]],
        "\\M\\\\x\\": [[1, 1, 0], [0, 0, 1]],
    },
    "\\R2_Long_Name\\": {
        "m": [[1, 0, 0], [0, 1, 1]],
        "\\M\\\\x\\": [[0, 0, 1], [1, 1, 0]],
    },
    "\\R\\\\y\\": {
        "m": [[1, 1, 1], [0, 0, 0]],
        "\\M\\\\x\\": [[0, 1, 1], [1, 0, 0]],
    },
    "nr.\\O\\\\p\\": {
        "\\m.x\\": [[1, 0, 1], [0, 1, 0]],
        "\\I\\\\n\\": [[0, 0, 0], [1, 1, 1]],
    },
}


# Extended identifiers that NVC does not find by name: a twin that differs only
# in case is declared before them, or, with a backslash written once, the name
# is that of a record field.
NVC_NOT_FOUND = (
    "\\ext_sig\\",
    "\\back\\\\slash\\",
    "\\Back\\\\slash\\",
    "\\FOO\\",
    "\\GEN\\",
    "\\X_Rec\\\\.\\\\f\\",
)


def may_be_missing(name: str) -> bool:
    """Whether a lookup by name of the existing extended identifier *name*, or
    of an object in it, can give no object (KeyError, or IndexError for an
    iteration of a generate) before the parent is iterated, because the
    simulator would give another object or none.

    NVC matches extended identifiers ignoring case and returns the first one
    declared, writes a backslash in one once, and does not find names with a
    ':' in them. GHDL looks a name up in lower case. Other simulators must find
    every one."""
    if not name.startswith("\\"):
        return False
    if IS_NVC:
        return ":" in name or name in NVC_NOT_FOUND
    if IS_GHDL:
        return name != name.lower()
    return False


def lookup(parent: Any, name: str) -> Any:
    """*parent[name]*, or None if it is not found."""
    try:
        return parent[name]
    except KeyError:
        return None


def check_exact(parent: Any, names: dict[str, int], strict: bool = False) -> None:
    """Every name in *names* gives the object with its value, or none where the
    simulator does not find it by name (unless *strict*)."""
    for name, value in names.items():
        handle = lookup(parent, name)
        if handle is None:
            assert not strict and may_be_missing(name), f"{name} not found"
        else:
            assert handle.value.to_unsigned() == value, f"{name} is another object"


# Handles looked up before iterating the design, checked again after it:
# a function giving the handle again, the handle, and its parent.
LOOKED_UP: list[tuple[str, Any, Any, Any]] = []
# Checks of objects not found by name before iterating the design, done again
# after it: the name, and the check.
DEFERRED: list[tuple[str, Callable[[Any], None]]] = []


def remember(what: str, again: Any, handle: Any, parent: Any) -> Any:
    if handle is not None:
        LOOKED_UP.append((what, again, handle, parent))
    return handle


def resolve(dut: Any, path: str) -> Any:
    """Follow a dotted path with optional ``[index]`` parts using public API."""
    handle = dut
    for part in path.split("."):
        name, _, index = part.partition("[")
        handle = getattr(handle, name)
        if index:
            handle = handle[int(index.rstrip("]"))]
    return handle


def discover_all(handle: Any) -> None:
    """Iterate the whole hierarchy below *handle*."""
    if isinstance(handle, (HierarchyObject, HierarchyArrayObject)):
        for child in handle:
            discover_all(child)


def native_children(parent: Any) -> dict[str, Any]:
    """The children of *parent* (a Python object or a simulator handle) as the
    simulator iterates them, by reported name (not through the cache of the
    Python handle)."""
    handle = getattr(parent, "_handle", parent)
    return {h.get_name_string(): h for h in handle.iterate(cocotb.simulator.OBJECTS)}


def check_or_defer(
    dut: Any, name: str, check: Callable[[Any], None], parent: Any
) -> bool:
    """Check *dut[name]* now, or after iterating the design if the simulator
    does not find it by name. Whether the check is deferred."""
    handle = lookup(dut, name)
    if handle is None:
        assert may_be_missing(name), f"{name} not found"
        DEFERRED.append((name, check))
        return True
    remember(name, lambda: dut[name], handle, parent)
    check(handle)
    return False


@cocotb.test
async def root_lookup_matches_dut(dut: Any) -> None:
    """The toplevel looked up by name in another spelling is the ``dut`` object."""
    root = cocotb.simulator.get_root_handle(dut._name.upper())
    assert root is not None
    assert _make_sim_object(root) is dut


@cocotb.test
@cocotb.parametrize(spelling=SPELLINGS)
async def case_lookup_before_discovery(dut: Any, spelling: Spelling) -> None:
    """All spellings of a basic identifier give the same handle (no iteration yet)."""
    path, others, _ = spelling
    handle = resolve(dut, path)
    for other in others:
        assert resolve(dut, other) is handle, f"{other} is not {path}"


@cocotb.test
async def extended_lookup_is_exact(dut: Any) -> None:
    """An extended identifier gives exactly its object or none, and is not found
    in another case or written with a single backslash."""
    check_exact(dut, EXTENDED)
    for name in OTHER_CASE[:-1] + NOT_SOURCE_NAMES:
        with pytest.raises(KeyError):
            dut[name]


@cocotb.test
async def dotted_path_to_extended_names(dut: Any) -> None:
    """A dotted path gives the object found step by step, or none. Runs before
    anything else looks up Plain_Blk."""
    dotted = {name: lookup(dut, "plain_blk." + name) for name in PLAIN_BLK}
    with pytest.raises(KeyError):
        dut["plain_blk." + OTHER_CASE[-1]]
    check_exact(dut.Plain_Blk, PLAIN_BLK)
    for name in PLAIN_BLK:
        step = remember(
            name,
            lambda name=name: dut.Plain_Blk[name],
            lookup(dut.Plain_Blk, name),
            dut.Plain_Blk,
        )
        if dotted[name] is None:
            # also when Plain_Blk has been iterated (random test order): the
            # dotted name is looked up in the simulator, not in the cache
            assert step is None or may_be_missing(name), name
        else:
            assert dotted[name] is step, name


@cocotb.test
async def native_dotted_name_is_stepwise_one(dut: Any) -> None:
    """A dotted name looked up with GPIDiscovery.NATIVE gives the object the
    lookup one name at a time gives, or none."""
    native = dut._handle.get_handle_by_name("Plain_Blk.\\foo\\", GPIDiscovery.NATIVE)
    assert native is not None
    assert _make_sim_object(native).value.to_unsigned() == 0x8
    # not stored, but its children are those of the object found by AUTO
    step = dut.Plain_Blk["\\foo\\"]
    child = native.get_handle_by_index(0)
    if IS_GHDL:
        # GHDL gives no element of this vector by index: the child of a
        # generate found in its first iteration (gh-2594) instead
        assert child is None
        native = dut._handle.get_handle_by_name("u_sub.U_Sub", GPIDiscovery.NATIVE)
        assert native is not None
        child = native.get_handle_by_name("g")
        assert child is not None
        assert child == dut.u_sub.U_Sub._handle.get_handle_by_name("g")
    else:
        assert child is not None
        assert child == step._handle.get_handle_by_index(0)

    native = dut._handle.get_handle_by_name("u_sub.sub_sig", GPIDiscovery.NATIVE)
    assert native is not None
    assert native.get_type() == dut.u_sub.sub_sig._handle.get_type()

    # GHDL is unable to access generate iterations by name (gh-2594), and
    # Riviera-PRO names them gen__0
    if not (IS_GHDL or IS_RIVIERA):
        native = dut._handle.get_handle_by_name("gen(0).g_sig", GPIDiscovery.NATIVE)
        assert native is not None
        assert native.get_type() == dut.gen[0].g_sig._handle.get_type()

    for name in ("gen.data_in", "plain_blk.\\Foo\\"):
        assert dut._handle.get_handle_by_name(name, GPIDiscovery.NATIVE) is None


@cocotb.skipif(
    IS_GHDL, reason="GHDL looks a name up in lower case, so it finds no \\Blk\\"
)
@cocotb.test
async def extended_region_keeps_identity(dut: Any) -> None:
    """A region with an extended name, and names in it."""
    twins = dut.Twins
    blk = remember("\\Blk\\", lambda: dut.Twins["\\Blk\\"], twins["\\Blk\\"], twins)
    sig = remember("\\Blk\\.b_sig", lambda: twins["\\Blk\\"].B_Sig, blk.b_sig, blk)
    assert blk.B_SIG is sig
    assert sig.value.to_unsigned() == 0xA
    assert dut["Twins.\\Blk\\.\\Sig\\"] is blk["\\Sig\\"]


@cocotb.test
async def region_twins_keep_their_children(dut: Any) -> None:
    """In regions whose extended names differ only in case, a name gives the
    object in the region it is looked up in, or none; never the one in a
    twin. Runs before anything is looked up in \\BLK\\ and \\blk\\."""
    regions = native_children(dut.Twins)
    for region, value in TWIN_REGIONS.items():
        rgn = regions[region]
        found = rgn.get_handle_by_name("B_SIG")
        if found is None:
            assert IS_GHDL and may_be_missing(region), region
            continue
        assert _make_sim_object(found).value.to_unsigned() == value, region
        # GHDL is unable to access record types (gh-2591)
        if not IS_GHDL:
            rec = rgn.get_handle_by_name("br")
            assert rec is not None, region
            field = rec.get_handle_by_name("field_b")
            assert field is not None, region
            assert _make_sim_object(field).value.to_unsigned() == value, region
        # GHDL is unable to access generate iterations (gh-2594). An iteration
        # of the generate found by iteration is indexed in the simulator, in
        # the region of the generate.
        if not IS_GHDL:
            gen = native_children(rgn)["tg"]
            it = gen.get_handle_by_index(1)
            assert it is not None, region
            t_sig = it.get_handle_by_name("T_Sig")
            assert t_sig is not None, region
            assert _make_sim_object(t_sig).value.to_unsigned() == value, region
    # only in \Blk\: looked up in \BLK\, the simulator may resolve the full
    # name through \Blk\
    assert regions["\\BLK\\"].get_handle_by_name("\\Sig\\") is None


@cocotb.skipif(IS_GHDL, reason="GHDL is unable to access record types (gh-2591)")
@cocotb.test
async def extended_record_fields_by_name(dut: Any) -> None:
    """A field with an extended name gives exactly its object or none, in
    records with a basic and an extended name."""
    for record, fields in EXT_RECORDS.items():
        check_exact(dut[record], fields)
        # not the field \f.x\
        with pytest.raises(KeyError):
            dut[record]["x\\"]
    # a name of a field of a record in it (\in\.\f\ with a backslash written
    # once), and a field with ':' for '.': not fields of these records
    with pytest.raises(KeyError):
        dut["\\N\\"]["\\in\\\\.\\\\f\\"]
    for name in ("rec_sig:field_a", "rx:\\f\\"):
        with pytest.raises(KeyError):
            dut[name]


@cocotb.test
async def name_below_generate_is_not_found(dut: Any) -> None:
    """Below a generate pseudo-region the names of the region it is in are not
    found, nor its iterations: they are reached by indexing."""
    for name in ("gen.data_in", "gen.gen_b", "gen.\\Gen\\"):
        with pytest.raises(KeyError):
            dut[name]
    for name in ("u_sub", "gen(0)", "gen_b", "GEN_B"):
        assert dut.gen._handle.get_handle_by_name(name) is None, name


@cocotb.test
async def generate_label_with_more_is_no_generate(dut: Any) -> None:
    """A name that starts with a generate label and has more after it is not
    the generate."""
    for name in ("gen(0)x", "gen(", "\\Gen\\(0)q", "u_sub.U_Sub(0)x"):
        with pytest.raises(KeyError):
            dut[name]


@cocotb.test
async def name_below_generate_is_not_in_its_region(dut: Any) -> None:
    """A name found below a generate is not the object of that name in the
    region the generate is in. Runs before anything else looks up u_sub.g."""
    inner = lookup(dut, "u_sub.U_Sub.g")
    outer = dut.u_sub.g
    assert int(outer.value) == 0
    if inner is not None:
        # GHDL finds names in the first iteration of a generate (gh-2594)
        assert IS_GHDL
        assert inner is not outer
        assert int(inner.value) == 1


@cocotb.test
async def generate_in_instance_of_its_name(dut: Any) -> None:
    """A generate whose label is the name of the instance it is in, in another
    case, is the generate, not the instance."""
    gen = dut.u_sub.U_SUB
    assert isinstance(gen, HierarchyArrayObject)
    # GHDL is unable to access generate iterations (gh-2594)
    if not IS_GHDL:
        assert int(gen[1].g.value) == 1
        assert len(list(gen)) == 2


@cocotb.skipif(
    IS_GHDL, reason="GHDL is unable to access generate iterations by name (gh-2594)"
)
@cocotb.test
async def generate_iteration_by_name_is_indexed_one(dut: Any) -> None:
    """A generate iteration found by name is the one found by indexing."""
    # Riviera-PRO names generate iterations gen__0
    names = ("gen__0", "GEN__0") if IS_RIVIERA else ("gen(0)", "GEN(0)")
    for name in names:
        found = dut._handle.get_handle_by_name(name)
        assert found is not None, name
        assert found == dut.gen[0]._handle, name
    if IS_RIVIERA:
        # and the iterations of an extended label \Gen__0\
        found = dut._handle.get_handle_by_name("\\Gen__0\\")
        assert found is not None
        it = _make_sim_object(found)
        assert not isinstance(it, HierarchyArrayObject)
        assert int(it.G_Sig.value) == 0


@cocotb.test
async def array_element_by_name_is_indexed_one(dut: Any) -> None:
    """An array element is reached by indexing the array; by name it is the
    same object or none."""
    found = dut._handle.get_handle_by_name("data_in(0)")
    if found is None:
        pytest.skip("the array element is not found by name")
    assert found == dut.data_in[0]._handle


def check_other_extended_generate(gen: Any) -> None:
    assert gen is not cocotb.top["\\Gen\\"]
    assert gen[1].G_Sig.value.to_unsigned() == 0xE


@cocotb.skipif(
    IS_GHDL,
    reason="GHDL looks names up in lower case, so it finds no generate with an "
    "upper case letter in its extended label",
)
@cocotb.skipif(
    IS_RIVIERA,
    reason="Riviera-PRO reports the iterations of an extended generate label as "
    "\\Gen__0\\, so the label is not found",
)
@cocotb.test
async def extended_generate_label(dut: Any) -> None:
    """Generates with extended labels that differ only in case are distinct,
    and an index reaches the iteration of the generate it is applied to."""
    gen = remember("\\Gen\\", lambda: dut["\\Gen\\"], dut["\\Gen\\"], None)
    sig = remember(
        "\\Gen\\[0].g_sig", lambda: dut["\\Gen\\"][0].G_Sig, gen[0].G_SIG, gen[0]
    )
    assert gen[0].g_sig is sig
    assert int(sig.value) == 0
    with pytest.raises(KeyError):
        dut["\\gen\\"]
    other = lookup(dut, "\\GEN\\")
    if other is not None:
        assert other is not gen
        try:
            other[1]
        except (KeyError, IndexError):
            pass
        else:
            check_other_extended_generate(other)
            return
    assert may_be_missing("\\GEN\\")
    DEFERRED.append(("\\GEN\\", check_other_extended_generate))


def check_generate_with_backslash(value: int) -> Callable[[Any], None]:
    def check(gen: Any) -> None:
        # indexed through the GPI, not through the cache of the Python object
        by_index = gen._handle.get_handle_by_index(1)
        assert by_index is not None
        assert by_index in native_children(gen).values()
        assert int(_make_sim_object(by_index).X_Sig.value) == value
        assert [int(it.X_Sig.value) for it in gen] == [value, value]

    return check


def check_two_dimensional_array(expected: list[list[int]]) -> Callable[[Any], None]:
    def check(arr: Any) -> None:
        assert len(arr) == len(expected)
        assert [len(arr[i]) for i in range(len(expected))] == [
            len(row) for row in expected
        ]
        values = [
            [int(arr[i][j].value) for j in range(len(row))]
            for i, row in enumerate(expected)
        ]
        assert values == expected

    return check


@cocotb.skipif(
    IS_GHDL,
    reason="GHDL looks names up in lower case, so it finds no generate with an "
    "upper case letter in its extended label",
)
@cocotb.skipif(
    IS_RIVIERA,
    reason="Riviera-PRO reports the iterations of an extended generate label as "
    "\\Gen__0\\, so the label is not found",
)
@cocotb.test
async def extended_generate_label_with_backslash(dut: Any) -> None:
    """Generates with extended labels with a backslash in them: their iterations
    can be indexed and iterated."""
    check_or_defer(dut, "\\G\\\\X\\", check_generate_with_backslash(1), None)
    check_or_defer(dut, "\\G\\\\\\\\X\\", check_generate_with_backslash(0), None)
    with pytest.raises(KeyError):
        dut["\\g\\\\x\\"]


@cocotb.skipif(
    IS_RIVIERA,
    reason="Riviera-PRO reports the iterations of an extended generate label as "
    "\\Gen__0\\, so the label is not found",
)
@cocotb.test
async def extended_generate_label_in_lower_case(dut: Any) -> None:
    """A generate with an extended label in lower case is found by its label."""
    gen = remember("\\gl\\", lambda: dut["\\gl\\"], dut["\\gl\\"], None)
    assert isinstance(gen, HierarchyArrayObject)
    # the label in upper case is another identifier, which is not declared
    with pytest.raises(KeyError):
        dut["\\GL\\"]
    if IS_GHDL:
        # GHDL finds names in the first iteration of a generate (gh-2594)
        assert dut["\\gl\\.s"].value.to_unsigned() == 0xF
    else:
        with pytest.raises(KeyError):
            dut["\\gl\\.s"]
        assert gen[1].S.value.to_unsigned() == 0xF


def check_generate_with_paren(gen: Any) -> None:
    assert isinstance(gen, HierarchyArrayObject)
    # GHDL is unable to access generate iterations (gh-2594)
    if not IS_GHDL:
        assert len(list(gen)) == 2
        assert int(gen[1].P_Sig.value) == 1


@cocotb.skipif(
    IS_RIVIERA,
    reason="Riviera-PRO reports the iterations of an extended generate label as "
    "\\Gen__0\\, so the label is not found",
)
@cocotb.test
async def extended_generate_label_with_paren(dut: Any) -> None:
    """A generate whose extended label has a '(' in it is found and iterated."""
    if not check_or_defer(dut, "\\a(b\\", check_generate_with_paren, None):
        # and again after iterating the design
        DEFERRED.append(("\\a(b\\", check_generate_with_paren))


@cocotb.skipif(IS_GHDL, reason="GHDL does not find or iterate these arrays")
@cocotb.test
async def extended_two_dimensional_array(dut: Any) -> None:
    """Indexing an extended two-dimensional array reaches the right elements."""
    for name, expected in ARRAYS_2D.items():
        check_or_defer(dut, name, check_two_dimensional_array(expected), dut)


def check_record_with_backslash(fields: dict[str, int]) -> Callable[[Any], None]:
    def check(rec: Any) -> None:
        # iterated before any field is looked up by name
        assert sorted(native_children(rec)) == sorted(fields)
        for name, value in fields.items():
            # looked up through the GPI, not through the cache of the Python
            # object
            field = rec._handle.get_handle_by_name(name)
            assert field is not None, name
            assert int(_make_sim_object(field).value) == value, name

    return check


@cocotb.skipif(IS_GHDL, reason="GHDL is unable to access record types (gh-2591)")
@cocotb.test
async def record_fields_named_as_paths(dut: Any) -> None:
    """A record, or a record field, whose name with a backslash written once is
    the path to another record field (\\N\\\\.\\\\in\\, NVC's \\N\\.\\in\\) has its
    own fields. Runs before anything iterates Rec_Blk's records."""
    name = "\\N\\\\.\\\\in\\"
    # iterating a block gives none of its signals with Riviera-PRO 2026.04
    if IS_RIVIERA:
        sig = dut.Rec_Blk[name]._handle
    else:
        sig = native_children(dut.Rec_Blk)[name]
    field = sig.get_handle_by_name("\\f\\")
    assert field is not None
    assert _make_sim_object(field).value.to_unsigned() == 0x5
    # iterating dp later makes Riviera-PRO 2026.04 crash or hang
    if IS_RIVIERA:
        return
    dp = dut.Rec_Blk.dp
    assert dp["\\x\\\\.\\\\in\\"]["\\f\\"].value.to_unsigned() == 0xD
    assert dp["\\x\\"]["\\in\\"]["\\f\\"].value.to_unsigned() == 0x9


@cocotb.skipif(IS_GHDL, reason="GHDL is unable to access record types (gh-2591)")
@cocotb.test
async def records_with_backslash(dut: Any) -> None:
    """Records whose names differ only in the number of backslashes have their
    own fields."""
    for record, fields in BACKSLASH_RECORDS.items():
        check_or_defer(dut, record, check_record_with_backslash(fields), dut)


@cocotb.skipif(IS_GHDL, reason="GHDL is unable to access record types (gh-2591)")
@cocotb.test
async def two_dimensional_record_fields(dut: Any) -> None:
    """Indexing a two-dimensional record field reaches the right elements, also
    when the field is looked up with a dotted name."""
    for record, fields in RECORDS_2D.items():
        # indexing a field of a record in a record makes Riviera-PRO 2026.04
        # crash later
        if IS_RIVIERA and "." in record:
            continue
        for field, expected in fields.items():
            check_or_defer(
                dut, f"{record}.{field}", check_two_dimensional_array(expected), None
            )
            step = dut[record][field]
            check_two_dimensional_array(expected)(step)
            assert dut[f"{record}.{field}"] is step


@cocotb.test(stage=1)
async def handle_identity_survives_discovery(dut: Any) -> None:
    """Handles looked up by name stay the same objects after iterating the design."""
    before = {path: resolve(dut, path) for path, _, _ in SPELLINGS}
    # first looked up in a spelling that differs from the source
    first_other = dut.FIRST_OTHER
    gen_b = dut.GEN_B
    u_other = dut.U_OTHER
    # an instance, not a generate pseudo-region
    assert isinstance(u_other, HierarchyObject)
    u_other_sig = u_other.SUB_SIG
    assert u_other.sub_sig is u_other_sig
    # GHDL is unable to access signals in generate loops (gh-2594)
    gen_b_1 = None if IS_GHDL else dut.GEN_B[1]
    if gen_b_1 is not None:
        assert gen_b_1.G_SIG is gen_b_1.g_sig

    discover_all(dut)

    for path, handle in before.items():
        assert resolve(dut, path) is handle, f"{path} changed identity"
    for what, again, handle, parent in LOOKED_UP:
        assert again() is handle, f"{what} changed identity"
        # the simulator's iteration of the parent gives the same object (a
        # generate pseudo-region is not iterated as itself, and iterating a
        # block gives none of its signals with Riviera-PRO 2026.04)
        if parent is not None and not (IS_RIVIERA and parent is not dut):
            iterated = native_children(parent).values()
            assert handle._handle in iterated, f"{what} is not iterated"
    iterated = list(native_children(dut).values())
    assert first_other._handle in iterated
    assert u_other._handle in iterated
    assert dut.first_other is first_other
    assert dut.u_other.sub_sig is u_other_sig
    if gen_b_1 is not None:
        assert dut.gen_b[1] is gen_b_1
    # GHDL is unable to access signals in generate loops (gh-2594)
    if not IS_GHDL:
        assert gen_b._handle in iterated
        # iterations are only found if their names match the other spelling
        assert sum(1 for _ in gen_b) == 2


@cocotb.test(stage=2)
async def extended_lookup_after_discovery(dut: Any) -> None:
    """After iterating the design, every extended identifier is found by its
    source name and gives its own object, also those the simulator does not
    find by name."""
    discover_all(dut)
    check_exact(dut, EXTENDED, strict=True)
    check_exact(dut.Plain_Blk, PLAIN_BLK, strict=True)
    for name in NOT_SOURCE_NAMES:
        with pytest.raises(KeyError):
            dut[name]
    for name, check in DEFERRED:
        check(dut[name])


@cocotb.skipif(IS_GHDL, reason="GHDL is unable to access record types (gh-2591)")
@cocotb.test(stage=2)
async def extended_record_fields_after_discovery(dut: Any) -> None:
    """Fields with extended names are iterated by their source names, one key
    each, and each name gives its own field."""
    discover_all(dut)
    for record, fields in EXT_RECORDS.items():
        rec = dut[record]
        found = {
            name: _make_sim_object(h).value.to_unsigned()
            for name, h in native_children(rec).items()
        }
        assert found == fields, record
        assert sorted(rec._keys()) == sorted(fields), record
        check_exact(rec, fields, strict=True)
    for record, fields in BACKSLASH_RECORDS.items():
        rec = dut[record]
        found = {
            name: int(_make_sim_object(h).value)
            for name, h in native_children(rec).items()
        }
        assert found == fields, record
        assert sorted(rec._keys()) == sorted(fields), record


@cocotb.test(stage=2)
@cocotb.parametrize(spelling=SPELLINGS)
async def case_lookup_after_discovery(dut: Any, spelling: Spelling) -> None:
    """All spellings of a basic identifier give the same handle after iteration."""
    discover_all(dut)
    path, others, fresh = spelling
    handle = resolve(dut, path)
    for other in (*others, *fresh):
        assert resolve(dut, other) is handle, f"{other} is not {path}"


@cocotb.test(stage=2)
async def iterated_children_match_lookup(dut: Any) -> None:
    """Every child found by iteration is the object found by name, or none is
    found by that name."""
    parents = [dut, dut.u_sub]
    # GHDL is unable to access record types (gh-2591)
    if not IS_GHDL:
        parents += [
            dut.rec_sig,
            *(dut[record] for record in (*EXT_RECORDS, *BACKSLASH_RECORDS)),
        ]
    for parent in parents:
        for name, child in native_children(parent).items():
            # objects that some simulators add to iteration cannot be looked up
            # by name: "#IMPLICIT#" and "s__218_3" (Questa QIS flow, QSIM-84124)
            if name.startswith("#") or re.fullmatch(r"s__\d+_\d+", name):
                continue
            # GHDL is unable to access generate iterations by name (gh-2594)
            if IS_GHDL and name.endswith(")"):
                continue
            found = parent._handle.get_handle_by_name(name)
            if found is None:
                assert may_be_missing(name), name
            else:
                assert found == child, name


@cocotb.test(stage=2)
async def iterated_extended_identifiers_stay_distinct(dut: Any) -> None:
    """Iteration gives one object per extended identifier, with its value, and
    reports it by its source name."""
    found = {
        name: _make_sim_object(h).value.to_unsigned()
        for name, h in native_children(dut).items()
        if name in EXTENDED
    }
    assert found == EXTENDED
