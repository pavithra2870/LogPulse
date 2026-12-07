"""
The Log Analysis Agent: logs in, findings out.

    agent = LogAnalysisAgent()
    result = agent.run(df, labels)      # df = structured log table, labels = set of known bad VM ids (optional)

On Day 2 this class becomes one node in the multi-agent graph (for example LangGraph):
    input : structured log table
    output: dict with findings (evidence + risk + lead time), scores and baselines
Labels are only used to score the result, never to train or tune.
"""
import agreement
import detector_iforest as iforest
import detector_spawn as spawn
import early_warning
import error_spikes
import evaluate
import evidence
import features
from config import EXTREME_Z, VM_FEATURES, WINDOW_FEATURES, Z_THRESHOLD


class LogAnalysisAgent:
    def __init__(self, z=Z_THRESHOLD, extreme=EXTREME_Z):
        self.z, self.extreme = z, extreme

    def run(self, df, labels=frozenset()):
        windows = features.make_windows(df)
        vm = features.make_vm_table(df, labels)
        vtrain, vtest = vm[vm.source != "abnormal"], vm[vm.source == "abnormal"].copy()
        wtrain, wtest = windows[windows.source != "abnormal"], windows[windows.source == "abnormal"].copy()

        # detectors: all calibrated on the NORMAL logs only
        med, scale = spawn.fit_baseline(vm)
        vtest = spawn.score(vtest, med, scale, self.z)
        vtest["vm_if_score"], vtest["c_flag"], _ = iforest.fit_score(vtrain, vtest, VM_FEATURES)
        wtest["if_score"], wtest["if_flag"], _ = iforest.fit_score(wtrain, wtest, WINDOW_FEATURES)

        # decide, warn early, explain
        vtest = agreement.decide(vtest, self.extreme)
        life = early_warning.lifecycle(df)
        vtest, alarm_at, normal_over = early_warning.add_lead_time(vtest, life, set(vtrain.instance_id))
        findings = evidence.build(df, vtest, wtest, med)

        return {
            "findings": findings, "vm_scores": vtest, "windows": wtest, "vm_table": vm,
            "baseline": {"spawn_median_s": med, "spawn_sd_s": scale},
            "early_warning": {"alarm_at_s": alarm_at, "normal_vms_over": normal_over},
            "scoreboard": evaluate.scoreboard(vtest) if len(labels) else None,
            "error_spikes": error_spikes.check(df),
        }
