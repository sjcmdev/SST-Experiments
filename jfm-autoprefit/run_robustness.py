"""Matched perturbations on low/high HZB and synthetic 4p/6p representatives."""
from run_experiment import main

if __name__ == "__main__":
    for method in ["baseline", "prototype"]:
        for case_id in ["HZB-T181", "HZB-T330", "case-0004-SD-RsRsh-noise1",
                        "case-0009-SD-RsRsh-alpha-Rsh2-noise1"]:
            main(["--method", method, "--id", case_id, "--robust", "--resume"])
