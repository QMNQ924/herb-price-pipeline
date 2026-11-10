import pytest


def identity(source="kmzyw", frequency="daily"):
    return dict(source=source, herb="丹参", market="亳州市场" if frequency == "daily" else "",
                origin="山东", specification="统", frequency=frequency)


def request():
    return dict(url="https://www.kmzyw.com.cn/jiage/resouces/jsp/price_history_todaylist.jsp",
                method="POST", http_status=200, encode_uri_depth=1,
                params=dict(name="丹参", standard="统", origin="山东", site="亳州"))


def test_price_request_binds_market_to_independently_verified_identity():
    from herb_price_pipeline.multisource.storage import _validate_price_request
    entry = request()
    _validate_price_request(entry, identity())
    entry["params"]["site"] = "安国"
    with pytest.raises(ValueError, match="price request"):
        _validate_price_request(entry, identity())


@pytest.mark.parametrize("field,value", [("url", "https://evil.example/price"), ("method", "GET"),
                                          ("http_status", 403), ("encode_uri_depth", 2), ("params", {})])
def test_price_request_rejects_wrong_endpoint_or_semantics(field, value):
    from herb_price_pipeline.multisource.storage import _validate_price_request
    entry = request()
    entry[field] = value
    with pytest.raises(ValueError, match="price request"):
        _validate_price_request(entry, identity())


def test_price_request_missing_metadata_cannot_skip_validation():
    from herb_price_pipeline.multisource.storage import _validate_price_request
    with pytest.raises(ValueError, match="price request"):
        _validate_price_request({}, identity())


def test_yt_alias_and_km_monthly_have_precise_source_request_parameters():
    from herb_price_pipeline.multisource.storage import _validate_price_request
    yt = dict(identity("yt1998"), herb="牛膝", source_herb="怀牛膝")
    _validate_price_request(dict(url="https://www.yt1998.com/price/historyPriceQ!getHistoryPrice.do",
                                method="POST", http_status=200, encode_uri_depth=0,
                                params=dict(ycnam="怀牛膝", guige="统", chandi="山东", market="1")), yt)
    _validate_price_request(dict(url="https://www.kmzyw.com.cn/jiage/resouces/jsp/price_history_list.jsp",
                                method="POST", http_status=200, encode_uri_depth=2,
                                params=dict(name="丹参", standard="统", origin="山东")), identity(frequency="monthly"))
