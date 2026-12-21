# SPDX-FileCopyrightText: 2026 Maria Höller, German Aerospace Center (DLR)
#
# SPDX-License-Identifier: GPL-3.0-or-later

import moca_uncertainty_lca as moca

# import standard modules
import time
from datetime import timedelta

import bw2calc as bc
import bw2data as bd
import json

from create_test_project import TEST_PROJECT


def run_moca(iterations):
    # start a timer for time-tracking
    start_time = time.time()

    # initialize the Monte Carlo LCA
    mc_lca = moca.MonteCarloLCA(demand, lcia_methods=method, run_parallel=False)

    # execute the Monte Carlo simulation
    mc_lca.execute_monte_carlo(iterations=iterations)
    
    # end the timer and print the time elapsed
    end_time = time.time()
    duration = end_time - start_time
    dur_timedelta = timedelta(seconds=int(duration))

    # retrieve the results and write them to files
    mc_results = mc_lca.mc_results
    # mc_lca.print_stats()
    mc_lca.results_to_json(filename="moca_mc_results.json")
    mc_lca.stats_to_json(filename="moca_mc_stats.json")

    print(
        f"Time elapsed for moca: {duration:.2f} seconds = {duration // 60:.0f}:{int(duration % 60):02} minutes = {dur_timedelta}"
    )


def run_brightway(iterations):
    # start a timer for time-tracking
    start_time = time.time()

    # initialize the Monte Carlo LCA
    # (Brightway25 has no MonteCarloLCA class anymore: Monte Carlo is a regular LCA with distributions)
    mc_lca = bc.LCA(
        demand, method, calculation_config=bc.CalculationConfig(use_distributions=True)
    )
    mc_lca.lci()
    mc_lca.lcia()

    # execute the Monte Carlo simulation
    mc_results = []
    for _ in range(iterations):
        next(mc_lca)
        mc_results.append(mc_lca.score)

    # end the timer and print the time elapsed
    end_time = time.time()
    duration = end_time - start_time
    dur_timedelta = timedelta(seconds=int(duration))

    with open("bw_mc_results.json", "w") as f:
        json.dump(mc_results, f, indent=4)

    print(
        f"Time elapsed for Brightway25: {duration:.2f} seconds = {duration // 60:.0f}:{int(duration % 60):02} minutes = {dur_timedelta}"
    )


# this is the main function that is called when you press run
if __name__ == "__main__":

    # setting up Brightway
    bd.projects.set_current(TEST_PROJECT)  # change me!

    # specify the LCIA method / characterisation model
    method = ("EF v3.1", "climate change", "global warming potential (GWP100)")

    # build the demand dictionary for the Monte Carlo LCA
    demand = {bd.Database("foreground").get("fg_activity_0"): 1}
    
    ITERATIONS = 10000

    run_moca(iterations=ITERATIONS)
    run_brightway(iterations=ITERATIONS)
