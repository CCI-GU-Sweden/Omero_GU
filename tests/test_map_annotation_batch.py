from unittest.mock import Mock

import common.omero_getter_ctx as getters


def test_batch_lookup_scans_once_and_keeps_first_match(monkeypatch):
    class Annotation:
        def __init__(self, values):
            self.values = values

        def getValue(self):
            return self.values

    monkeypatch.setattr(getters, "MapAnnotationWrapper", Annotation)
    first = Annotation([("key", "value")])
    second = Annotation([("key", "value")])
    other = Annotation([("other", "value")])
    ctx = getters.OmeroGetterCtx(Mock())
    ctx.get_map_annotations = Mock(return_value=iter([Annotation([]), first, second, other]))
    result = ctx.get_map_annotations_for_pairs([("key", "value"), ("other", "value"), ("missing", "value")])
    assert result == {("key", "value"): first, ("other", "value"): other}
    ctx.get_map_annotations.assert_called_once()
