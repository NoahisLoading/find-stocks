"""validate_output lässt einen Stop NaN durch: abs(NaN - 92.5) > Toleranz ist immer falsch, der Vergleich greift nicht."""
import pytest
from pydantic import ValidationError

from find_stocks import candidate_review as cr
from tests.test_candidate_review import good_output, make_input


def test_stop_nan_in_der_modellantwort_faellt_durch():
    text = cr.ModelOutput.model_validate(good_output()).model_dump_json().replace("92.5,", "NaN,", 1)
    assert "NaN" in text
    with pytest.raises(ValidationError):
        cr.validate_output(text, make_input())
