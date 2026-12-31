import pytest

from aiodogstatsd import protocol, typedefs


@pytest.mark.parametrize(
    "in_, out",
    (
        (
            {
                "name": "name_1",
                "namespace": None,
                "value": "value_1",
                "type_": typedefs.MType.COUNTER,
                "tags": {},
                "sample_rate": 1,
            },
            b"name_1:value_1|c",
        ),
        (
            {
                "name": "name_2",
                "namespace": "namespace_2",
                "value": "value_2",
                "type_": typedefs.MType.COUNTER,
                "tags": {"tag_key_1": "tag_value_1", "tag_key_2": "tag_value_2"},
                "sample_rate": 0.5,
            },
            b"namespace_2.name_2:value_2|c|@0.5|#tag_key_1:tag_value_1,tag_key_2:tag_value_2",
        ),
        # Special characters must not end the metric or rewrite its other parts
        (
            {
                "name": "name\n3:1|c",
                "namespace": "name|space",
                "value": "value\n3:1|c",
                "type_": typedefs.MType.SET,
                "tags": {"k\ne:y|1,#": "v\r\na\x85l|u,e#1"},
                "sample_rate": 1,
            },
            b"name_space.name_3_1_c:value_3_1_c|s|#k_e_y_1__:v__a_l_u_e_1",
        ),
        # Everything else must be left as is
        (
            {
                "name": "name-4#a=b,c=d",
                "namespace": None,
                "value": -0.5,
                "type_": typedefs.MType.GAUGE,
                "tags": {
                    "path": "/hello/{name}",
                    "url": "http://0.0.0.0:80/?a=b c",
                    "city": "Zürich",
                    "status": 200,
                },
                "sample_rate": 1,
            },
            "name-4#a=b,c=d:-0.5|g|#path:/hello/{name},url:http://0.0.0.0:80/?a=b c,"
            "city:Zürich,status:200".encode(),
        ),
    ),
)
def test_build(in_, out):
    assert out == protocol.build(**in_)
