import csv
import io

import pandas as pd
import pytest

from herb_price_pipeline.training.dataset import _read_frame


def parse(data, n=2):
    return _read_frame(data, {"output_columns": ["id", "price", "value"], "output_rows": n})


@pytest.mark.parametrize("line_ending", ["\n", "\r\n"])
@pytest.mark.parametrize("text", ["统货", "多,等级", '引号"', "两行\n记录", "NULL", "\x00after"])
def test_fast_and_quoted_csv_keep_source_spelling(line_ending, text):
    content = io.StringIO(newline="")
    out = csv.writer(content, lineterminator=line_ending)
    rows = [["001", "3.000", text], [" name ", "-0", ""]]
    out.writerows([["id", "price", "value"], *rows])
    frame = parse(content.getvalue().encode("utf-8-sig"))
    pd.testing.assert_frame_equal(frame, pd.DataFrame(rows, columns=["id", "price", "value"]))


@pytest.mark.parametrize("data", [
    b"", b"id,id,value\nx,2,3\n", b"id,price,value\nx,2\n",
    b"id,price,value\nx,2,3,4\n", b"id,price,value\n", b'id,price,value\nx,2,"3\n',
    b"id,price,value\nx,2,3\n\ny,2,3\n", b"wrong,price,value\nx,2,3\n",
])
def test_fast_and_quoted_csv_reject_invalid_shapes(data):
    with pytest.raises(ValueError):
        parse(data, 1)


def test_same_width_wrong_count_is_rejected():
    with pytest.raises(ValueError, match="row count"):
        parse(b"id,price,value\nx,2,3")
