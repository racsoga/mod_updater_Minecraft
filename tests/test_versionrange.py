"""Rangos y versiones como los compara NeoForge (Maven) y Fabric."""

import pytest

from mod_updater.versionrange import compare, parse


@pytest.mark.parametrize("a,b,expected", [
    ("1.10", "1.9", 1),
    ("1.0", "1", 0),
    ("1.0.0", "1", 0),
    ("1.0-beta", "1.0", -1),
    ("1.0-alpha", "1.0-beta", -1),
    ("1.0-rc1", "1.0", -1),
    ("1.0-SNAPSHOT", "1.0", -1),
    ("1.0-sp", "1.0", 1),
    ("21.1.209", "21.1.21", 1),
    ("21.0.0-beta", "21.0.0", -1),
    ("21.1.80", "21.0.0-beta", 1),
    ("1.0a1", "1.0-alpha-1", 0),
    ("2.13.5", "2.13", 1),
    ("1.21.1", "1.21z", 1),  # Maven: un número va después de una sublista ("21z" = 21, [z])
])
def test_compare_like_maven(a, b, expected):
    assert compare(a, b) == expected
    assert compare(b, a) == -expected


@pytest.mark.parametrize("spec,version,inside", [
    ("[1.21.1]", "1.21.1", True),
    ("[1.21.1]", "1.21", False),
    ("[1.21,)", "1.21.1", True),
    ("[1.21.1, 1.22)", "1.21.1", True),
    ("[1.21.1,1.22)", "1.22", False),
    ("[1.21,1.21.1)", "1.21.1", False),
    ("[1.21,1.21.1]", "1.21.1", True),
    ("[21.0.0-beta,)", "21.1.209", True),
    ("[21-beta,)", "21.1.209", True),
    ("(,0.9]", "0.9", True),
    ("(,0.9]", "1.0", False),
    ("[0,)", "0.0.1", True),
    ("[1,2),[3,4)", "3.5", True),
    ("[1,2),[3,4)", "2.5", False),
    ("1.21.1", "1.20.1", True),  # versión suelta: solo recomendada, vale cualquiera
    ("*", "9", True),
    ("", "9", True),
])
def test_maven_ranges(spec, version, inside):
    assert parse(spec).contains(version) is inside


@pytest.mark.parametrize("spec", ["[1.0", "[1.0,2.0", "[2.0,1.0]", "(1.0)", "[${mc_version},)", "abc def", "[1,2,3]", "[1.21,1.21z)"])
def test_unreadable_ranges_are_none(spec):
    assert parse(spec) is None


@pytest.mark.parametrize("spec,version,inside", [
    (">=0.15.0", "0.16.9", True),
    (">=0.15.0", "0.14.0", False),
    ("~1.21", "1.21.1", True),
    ("~1.21", "1.22", False),
    ("1.21.x", "1.21.4", True),
    ("1.21.x", "1.22", False),
    (">=1.20 <1.21", "1.20.4", True),
    ("1.20.1 || 1.21.1", "1.21.1", True),
    ("^2.0.0", "3.0.0", False),
    ("*", "1", True),
])
def test_fabric_ranges(spec, version, inside):
    assert parse(spec, fabric=True).contains(version) is inside


def test_unreadable_fabric_range_is_none():
    assert parse(">=${version}", fabric=True) is None
