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
    mc_lca = moca.MonteCarloLCA(demand, lcia_method_name=lcia_method_name, run_parallel=True)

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

    # find all methods that belong to the specified characterisation model
    methods = [m for m in bd.methods if m[0] == lcia_method_name]
    keys = {m: f"{m[1]} [{bd.methods[m]['unit']}]" for m in methods}

    # initialize one MultiLCA for all impact categories, so that the inventory
    # is sampled and solved only once per iteration
    # (Brightway25 has no MonteCarloLCA class anymore: Monte Carlo is a regular LCA with distributions)
    demands = {"fu": {act.id: amount for act, amount in demand.items()}}
    config = {"impact_categories": methods}

    mc_lca = bc.MultiLCA(
        demands=demands,
        method_config=config,
        data_objs=bd.get_multilca_data_objs(functional_units=demands, method_config=config),
        calculation_config=bc.CalculationConfig(use_distributions=True),
    )
    mc_lca.lci()
    mc_lca.lcia()

    # execute the Monte Carlo simulation
    mc_results = {key: [] for key in keys.values()}
    for _ in range(iterations):
        next(mc_lca)
        for m in methods:
            mc_results[keys[m]].append(float(mc_lca.scores[(m, "fu")]))

    # end the timer and print the time elapsed
    end_time = time.time()
    duration = end_time - start_time
    dur_timedelta = timedelta(seconds=int(duration))
    
    with open("results\\bw_mc_results.json", "w") as f:
        json.dump(mc_results, f, indent=4)

    print(
        f"Time elapsed for Brightway25: {duration:.2f} seconds = {duration // 60:.0f}:{int(duration % 60):02} minutes = {dur_timedelta}"
    )


# this is the main function that is called when you press run
if __name__ == "__main__":

    # setting up Brightway
    bd.projects.set_current(TEST_PROJECT)  # change me!

    # specify the LCIA method / characterisation model
    lcia_method_name = "EF v3.1 no LT"

    # build the demand dictionary for the Monte Carlo LCA
    demand = {bd.Database("foreground").get("fg_activity_0"): 1}
    
    ITERATIONS = 10000

    run_moca(iterations=ITERATIONS)
    run_brightway(iterations=ITERATIONS)