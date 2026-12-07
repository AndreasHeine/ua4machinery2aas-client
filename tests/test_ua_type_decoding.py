"""Regression tests for OPC UA custom type decoding."""

import struct

import pytest
from asyncua.common.structures import StructGenerator
from asyncua.common.utils import Buffer
from asyncua.ua.ua_binary import struct_from_binary


@pytest.mark.parametrize(("mask", "description"), [(0, None), (1, "test")])
def test_legacy_job_order_with_optional_field_decodes(mask, description):
    """Decode a legacy type dictionary structure with optional job data."""
    xml = """
        <TypeDictionary xmlns:opc="http://opcfoundation.org/BinarySchema/">
            <opc:StructuredType Name="TestJobOrder">
                <opc:Field Name="JobOrderID" TypeName="opc:String"/>
                <opc:Field Name="Description" TypeName="opc:String" SwitchField="HasDescription"/>
            </opc:StructuredType>
        </TypeDictionary>
    """
    generator = StructGenerator()
    generator.make_model_from_string(xml)
    job_order_type = generator.get_python_classes({})["TestJobOrder"]

    payload = struct.pack("<Ii", mask, 3) + b"job"
    if description is not None:
        payload += struct.pack("<i", 4) + b"test"
    decoded = struct_from_binary(job_order_type, Buffer(payload))

    assert decoded.JobOrderID == "job"
    assert decoded.Description == description
