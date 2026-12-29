import os

import pytest

from app.services.trial_service import TrialError, TrialManager
from app.services.trial_store import SqlTrialStore, metadata

FNS = [{"file_path": "a.py", "line": i, "end_line": i, "name": "f", "source": "x"} for i in (1, 2, 3)]


def test_two_workers_cannot_change_one_trial_and_cancel_crosses_workers(tmp_path):
    url = os.getenv("TEST_DATABASE_URL", f"sqlite:///{tmp_path}/c.db")
    metadata.drop_all(SqlTrialStore(url).engine)
    metadata.create_all(SqlTrialStore(url).engine)
    one, two = TrialManager(store=SqlTrialStore(url)), TrialManager(store=SqlTrialStore(url))
    trial = one.create_trial("o/r", FNS)
    held = one._acquire_trial(trial.trial_id)
    with pytest.raises(TrialError) as busy:
        two._acquire_trial(trial.trial_id)
    assert busy.value.code == "BUSY"
    two.cancel(trial.trial_id)
    with pytest.raises(TrialError) as stopped:
        one._check_cancelled(held)
    assert stopped.value.code == "CANCELLED"
    one._release(held)
    two._release(two._acquire_trial(trial.trial_id))
