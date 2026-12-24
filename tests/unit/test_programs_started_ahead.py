"""Ticket 178: a test's programs start beside those of its file's other tests (``ahead`` in
tests/conftest.py). Each test still reads its own job's answer, in its own folder."""
import pytest


def _job(folder, environment, word="alone"):
    (folder / "said.txt").write_text(word, encoding="utf-8")
    return word, folder, sorted(environment)


@pytest.mark.parametrize("word", ["one", "two", "three", "four", "five", "six"])
@pytest.mark.ahead(job=_job)
def test_a_test_gets_the_answer_and_the_folder_of_its_own_job(tmp_path, ahead, word):
    assert ahead[:2] == (word, tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["said.txt"]
    assert (tmp_path / "said.txt").read_text(encoding="utf-8") == word


@pytest.mark.ahead(job=_job)
def test_a_job_gets_the_environment_the_tests_run_in(ahead):
    assert ahead[0] == "alone" and "TD_BUILDER_USER_DIR" in ahead[2]


@pytest.mark.ahead(job=lambda folder, environment: 1 / 0)
def test_what_a_job_raises_is_raised_in_its_own_test(request):
    with pytest.raises(ZeroDivisionError):
        request.getfixturevalue("ahead")
