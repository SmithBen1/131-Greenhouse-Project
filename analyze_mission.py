import math
import matplotlib
import matplotlib.pyplot as plt
import pandas as pd

from martian_greenhouse_sim.constants import (
    SOL_SECONDS,
    M4_SENSOR_FAULTS,
    LETTUCE_TEMP_DAY_C,
    LETTUCE_TEMP_NIGHT_C,
)
from martian_greenhouse_sim.simulation import (
    load_student_controller,
    load_student_hardware,
    run_simulation,
)

# Settings (change these here, not inside the code below)
SEEDS = (42, 7, 1234)  # missions to fly; the assignment requires 42
MISSION_SOLS = 30  # length of each mission in sols
TEMP_BAND_C = 2.0  # "in band" means within +/- 2 deg C of setpoint
CO2_LOW_PPM = 800.0  # bottom of the CO2 target band (ppm)
CO2_HIGH_PPM = 1000.0  # top of the CO2 target band (ppm)
J_PER_KWH = 3_600_000.0  # joules in one kilowatt-hour
PLOT_SEED = 42  # mission shown in the single-mission plots
COMPARE_COLUMN = "energy_kwh"  # per_sol_metrics column for the comparison plot


def setpoint_c(time_s):
    """Return the temperature setpoint (deg C) at a mission time.

    The log does not record the setpoint, so we rebuild it with the
    simulator's day rule: daytime when sin(2*pi*time_s/SOL_SECONDS - pi/2) > 0.

    Input:
        time_s (float): mission time in seconds.
    Output:
        float: 23.0 during the day, 18.0 at night.
    """
    if math.sin(2 * math.pi * time_s / SOL_SECONDS - math.pi / 2) > 0:
        return LETTUCE_TEMP_DAY_C
    else:
        return LETTUCE_TEMP_NIGHT_C


def find_windows(flags, times):
    """Return the (start, end) time of every run of True values.

    Used for dust_storm_active, co2_freeze_active and scd41_drift_active.

    Inputs:
        flags (list or Series of bool): True while the event is happening.
        times (list or Series of float): time of each row, same length.
    Output:
        list of (start, end) tuples, one per event. start is the time of the
        first True row and end is the time of the last True row.
    """
    windows = []
    previous = None  # time of the row before the current one
    start = None  # time the current event began (None = no event)

    for flag, t in zip(flags, times):  # walk both lists side by side
        if flag and start is None:  # a new event just began
            start = t
        elif not flag and start is not None:  # the event just ended
            windows.append((start, previous))
            start = None
        previous = t

    if start is not None:  # event still running at the end
        windows.append((start, previous))

    return windows


def summarize_sol(rows):
    """Compute the per-sol metrics for one complete sol of one mission.

    Input:
        rows (DataFrame): the log rows for one sol.
    Output:
        dict with mean_temp_error_c, pct_temp_in_band, pct_co2_in_band,
        energy_kwh, storm, k30_frozen_min and scd41_drift_min.
    """
    # Setpoint for every row, then the absolute temperature error (deg C)
    setpoints = rows["time_s"].apply(setpoint_c)
    temp_error = (rows["t_in_c"] - setpoints).abs()

    # Length of each row's interval in seconds (60 s by default)
    interval_s = rows["interval_end_s"] - rows["interval_start_s"]

    # CO2 in band: 800 to 1000 ppm inclusive
    co2_in_band = rows["co2_ppm"].between(CO2_LOW_PPM, CO2_HIGH_PPM)

    return {
        "mean_temp_error_c": temp_error.mean(),
        "pct_temp_in_band": 100.0 * (temp_error <= TEMP_BAND_C).mean(),
        "pct_co2_in_band": 100.0 * co2_in_band.mean(),
        # energy (kWh) = sum of watts * seconds, divided by 3,600,000 J/kWh
        "energy_kwh": (rows["electrical_w"] * interval_s).sum() / J_PER_KWH,
        "storm": bool(rows["dust_storm_active"].any()),
        # minutes = sum of interval seconds where the fault was on, / 60
        "k30_frozen_min": interval_s[rows["co2_freeze_active"]].sum() / 60.0,
        "scd41_drift_min": interval_s[rows["scd41_drift_active"]].sum() / 60.0,
    }


def mark_windows(ax, windows, color, label):
    """Shade each (start, end) window on a plot, labeling only the first.

    Inputs:
        ax: the matplotlib axes to draw on.
        windows (list of tuples): output of find_windows, in sols.
        color (str): shading color.
        label (str): legend label for this kind of window.
    Output:
        None (draws on ax).
    """
    for i, (start, end) in enumerate(windows):
        ax.axvspan(
            start,
            end,
            color=color,
            alpha=0.2,
            label=label if i == 0 else None,
        )


# Part 1: fly the missions and save each log (code from the assignment)
controller = load_student_controller(search_dirs=["."])
hardware = load_student_hardware(search_dirs=["."])

results = {}  # added: keeps each result for the scoreboard in Part 4
for seed in SEEDS:
    result = run_simulation(
        days=MISSION_SOLS,
        seed=seed,
        controller_cls=controller,
        hardware=hardware,
        log_records=True,
        sensor_overrides=M4_SENSOR_FAULTS,
    )
    results[seed] = result  # added: keeps this mission's result
    with open(f"mission_log_{seed}.csv", "w") as f:
        f.write(result.to_csv())

# Part 2: per-sol metrics from the saved logs
logs = {}  # seed -> DataFrame of that mission's per-tick log
metric_rows = []  # one dict per complete sol, collected for the CSV

for seed in SEEDS:  # loop over missions
    log = pd.read_csv(f"mission_log_{seed}.csv")

    # The CSV stores True/False as text, so convert the flag columns to bool
    for col in ("dust_storm_active", "co2_freeze_active", "scd41_drift_active"):
        log[col] = log[col].astype(str) == "True"

    # Whole-sol number for each row (sol 0, 1, 2, ...)
    log["sol_number"] = (log["time_s"] // SOL_SECONDS).astype(int)
    logs[seed] = log

    # Loop over sols; only complete sols (0 to 29) go in the table
    for sol in range(MISSION_SOLS):
        rows = log[log["sol_number"] == sol]
        if rows.empty:  # mission ended early (crop died), stop
            break
        row = {"seed": seed, "sol": sol}
        row.update(summarize_sol(rows))
        metric_rows.append(row)

per_sol = pd.DataFrame(metric_rows)
per_sol.to_csv("per_sol_metrics.csv", index=False)

# Fault and storm windows for every mission (for the commissioning findings)
for seed in SEEDS:  # loop over missions
    log = logs[seed]
    sols = log["time_s"] / SOL_SECONDS  # row times in sols
    print(f"\nSeed {seed} fault and storm windows (from the log, in sols):")
    for name, col in (
        ("Dust storm", "dust_storm_active"),
        ("K30 freeze", "co2_freeze_active"),
        ("SCD41 drift", "scd41_drift_active"),
    ):
        for start, end in find_windows(log[col], sols):
            print(f"  {name}: sol {start:.2f} to {end:.2f}")

# Part 3: plots (single-mission plots use PLOT_SEED)
log = logs[PLOT_SEED]
sol_axis = log["time_s"] / SOL_SECONDS  # x axis in sols
storm_windows = find_windows(log["dust_storm_active"], sol_axis)
freeze_windows = find_windows(log["co2_freeze_active"], sol_axis)
drift_windows = find_windows(log["scd41_drift_active"], sol_axis)
setpoint_line = log["time_s"].apply(setpoint_c)

# Plot 1: temperature tracking with setpoints, +/- 2 deg C band and storm
fig, ax = plt.subplots(figsize=(10, 4.5))
ax.plot(
    sol_axis,
    log["t_in_c"],
    lw=0.6,
    color="tab:blue",
    label="Cabin temperature (t_in_c)",
)
ax.plot(
    sol_axis,
    setpoint_line,
    lw=1.0,
    color="black",
    label="Setpoint (23 °C day / 18 °C night)",
)
ax.fill_between(
    sol_axis,
    setpoint_line - TEMP_BAND_C,
    setpoint_line + TEMP_BAND_C,
    color="gray",
    alpha=0.25,
    label="±2 °C band",
)
mark_windows(ax, storm_windows, "orange", "Dust storm")
ax.set_title(f"Temperature Tracking, Seed {PLOT_SEED}")
ax.set_xlabel("Mission time (sol)")
ax.set_ylabel("Temperature (°C)")
ax.legend(loc="lower right", fontsize=8)
fig.tight_layout()
fig.savefig("plot1_temperature_tracking.png", dpi=150)
plt.show()

# Plot 2: true CO2 and both sensor readings, with fault windows
fig, ax = plt.subplots(figsize=(10, 4.5))
ax.plot(
    sol_axis,
    log["co2_k30_reading"],
    lw=0.5,
    color="tab:red",
    label="K30 reading",
)
ax.plot(
    sol_axis,
    log["co2_scd41_reading"],
    lw=0.5,
    color="tab:blue",
    label="SCD41 reading",
)
ax.plot(
    sol_axis,
    log["co2_ppm"],
    lw=0.8,
    color="black",
    label="Actual CO2 (co2_ppm)",
)
ax.axhspan(
    CO2_LOW_PPM,
    CO2_HIGH_PPM,
    color="green",
    alpha=0.1,
    label="Target band (800–1000 ppm)",
)
mark_windows(ax, freeze_windows, "red", "K30 freeze")
mark_windows(ax, drift_windows, "purple", "SCD41 drift")
ax.set_title(f"CO2 and Sensor Readings, Seed {PLOT_SEED}")
ax.set_xlabel("Mission time (sol)")
ax.set_ylabel("CO2 concentration (ppm)")
ax.legend(loc="upper right", fontsize=8, ncol=2)
fig.tight_layout()
fig.savefig("plot2_co2_readings.png", dpi=150)
plt.show()

# Plot 3: actuator effort (heater and LEDs)
fig, axes = plt.subplots(2, 1, figsize=(10, 5.5), sharex=True)
axes[0].plot(
    sol_axis,
    log["heater_pct"],
    lw=0.4,
    color="tab:red",
    label="Heater",
)
axes[0].set_ylabel("Heater output (%)")
axes[0].legend(loc="upper right", fontsize=8)
axes[0].set_title(f"Actuator Effort, Seed {PLOT_SEED}")

axes[1].plot(
    sol_axis,
    log["led_pct"],
    lw=0.4,
    color="tab:green",
    label="LEDs",
)
mark_windows(axes[1], storm_windows, "orange", "Dust storm")
axes[1].set_ylabel("LED output (%)")
axes[1].set_xlabel("Mission time (sol)")
axes[1].legend(loc="upper right", fontsize=8)
fig.tight_layout()
fig.savefig("plot3_actuator_effort.png", dpi=150)
plt.show()

# Plot 4: one per-sol metric vs sol, one line per mission
fig, ax = plt.subplots(figsize=(10, 4.5))
for seed in SEEDS:
    mission = per_sol[per_sol["seed"] == seed]
    ax.plot(
        mission["sol"],
        mission[COMPARE_COLUMN],
        marker="o",
        ms=3,
        label=f"Seed {seed}",
    )
ax.set_title("Heater and LED Energy per Sol, All Missions")
ax.set_xlabel("Sol")
ax.set_ylabel("Energy per sol (kWh)")
ax.legend(fontsize=8)
fig.tight_layout()
fig.savefig("plot4_energy_comparison.png", dpi=150)
plt.show()

# Part 4: scoreboard (these numbers come from result, not from the log)
print("\nScoreboard (headline metrics from result.summary, not the log)")
print(
    f"{'Seed':>6} {'Temp MAE (C)':>13} {'CO2 in band':>12} "
    f"{'Sols survived':>14} {'Launch mass (kg)':>17}"
)
for seed in SEEDS:
    r = results[seed]
    print(
        f"{seed:>6} {r.mean_temp_error_c:>13.2f} "
        f"{100 * r.co2_in_range_fraction:>11.1f}% "
        f"{r.sols_survived:>14.2f} {r.launch_mass_kg:>17.1f}"
    )

# Worst value of each metric across missions (the graded test scores the
# worst mission): highest error, lowest CO2 %, fewest sols, heaviest mass
worst_mae = max(r.mean_temp_error_c for r in results.values())
worst_co2 = min(r.co2_in_range_fraction for r in results.values())
worst_sols = min(r.sols_survived for r in results.values())
worst_mass = max(r.launch_mass_kg for r in results.values())

print(
    f"{'Worst':>6} {worst_mae:>13.2f} {100 * worst_co2:>11.1f}% "
    f"{worst_sols:>14.2f} {worst_mass:>17.1f}"
)
print(
    "\nPer-sol metrics in per_sol_metrics.csv are computed from the log "
    "and can differ slightly from the headline metrics above."
)