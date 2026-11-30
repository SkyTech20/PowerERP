"""Unit tests of the XML of the PowerERP web services (PowerWARE-compatible format): no Flask app, no database."""

import pytest
from defusedxml import DefusedXmlException

from powererp.integrations.powerware.xml import dict_to_xml, parse_dsinput, xml_escape, xml_int


def test_escape_drops_the_characters_xml_forbids():
    assert xml_escape("R&D\x01 <b>\x0b\tok\n") == "R&amp;D &lt;b&gt;\tok\n"
    assert xml_escape(None) == "" and xml_escape(12) == "12"
    assert "\x02" not in dict_to_xml({"cName": "a\x02b"})


def test_integers_are_numbers_only():
    assert (xml_int(3), xml_int("12"), xml_int(" 7 "), xml_int("1<b>"), xml_int(None), xml_int("")) == (
        "3",
        "12",
        "7",
        "0",
        "0",
        "0",
    )


def test_dsinput_refuses_entities():
    with pytest.raises(DefusedXmlException):
        parse_dsinput('<!DOCTYPE d [<!ENTITY a "aaa">]><dsInput><ttInputHD><c>&a;</c></ttInputHD></dsInput>')
    header, lines = parse_dsinput("<dsInput><ttInputHD><cNoFourn> X </cNoFourn></ttInputHD><ttInputDT/></dsInput>")
    assert header == {"cNoFourn": "X"} and lines == [{}]
