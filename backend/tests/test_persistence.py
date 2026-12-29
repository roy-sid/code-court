import os

from app.services.trial_service import TrialManager, TrialStage
from app.services.trial_store import SqlTrialStore, metadata


def test_trial_survives_restart_and_busy_is_recovered(tmp_path):
    url = os.getenv("TEST_DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    store = SqlTrialStore(url)
    metadata.create_all(store.engine)
    fns = [{"file_path": "a.py", "line": i, "end_line": i, "name": f"f{i}",
            "source": "def f(): pass"} for i in (1, 2, 3)]
    first = TrialManager(store=store)
    trial = first.create_trial("o/r", fns)
    trial.rejected.add(("a.py", 1, 1))
    trial.strikes[("a.py", 2, 2)] = 1
    trial.stage = TrialStage.BUSY
    store.save(trial)

    restored = TrialManager(store=SqlTrialStore(url)).get_trial(trial.trial_id)
    assert restored.stage == TrialStage.READY
    assert restored.rejected == trial.rejected and restored.strikes == trial.strikes
    assert restored.candidates == trial.candidates
