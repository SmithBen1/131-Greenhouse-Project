from martian_greenhouse_sim.constants import M4_SENSOR_FAULTS
from martian_greenhouse_sim.simulation import (
    load_student_controller,
    load_student_hardware,
    run_simulation,
)

controller = load_student_controller(search_dirs=["."])
hardware = load_student_hardware(search_dirs=["."])
for seed in (42, 7, 1234):
    result = run_simulation(days=30, seed=seed, controller_cls=controller,
                            hardware=hardware, log_records=True,
                            sensor_overrides=M4_SENSOR_FAULTS)
    with open(f"mission_log_{seed}.csv", "w") as f:
        f.write(result.to_csv())