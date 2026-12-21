# SPDX-FileCopyrightText: 2026 Maria Höller, German Aerospace Center (DLR)
#
# SPDX-License-Identifier: GPL-3.0-or-later

# import standard modules
import time
from datetime import timedelta

import numpy as np
import bw2data as bd
import bw2io as bi
from stats_arrays import LognormalUncertainty

# name of the test project (different from the Brightway2 test project 'moca_test_project')
TEST_PROJECT = "moca_test_project_bw25"

# biosphere flows (name, categories) of the background activities: common emissions that are characterised by most
# impact categories of EF v3.1 (randomly chosen flows are often not characterised at all, which results in scores of 0)
BIOSPHERE_FLOWS = [
    ("Carbon dioxide, fossil", ("air",)),
    ("Methane, fossil", ("air",)),
    ("Dinitrogen monoxide", ("air",)),
    ("Sulfur dioxide", ("air",)),
    ("Nitrogen oxides", ("air",)),
    ("Ammonia", ("air",)),
    ("Particulate Matter, < 2.5 um", ("air",)),
    ("Phosphate", ("water",)),
    ("Benzene", ("air",)),
    ("Carbon monoxide, fossil", ("air",)),
    # one flow for each EF v3.1 impact category that the flows above do not cover
    ("Methane, non-fossil", ("air",)),  # climate change: biogenic
    ("Carbon dioxide, from soil or biomass stock", ("air",)),  # climate change: land use and land use change
    ("Gas, natural", ("natural resource", "in ground")),  # energy resources: non-renewable
    ("Chromium VI", ("air",)),  # human toxicity: carcinogenic, inorganics
    ("Radon-222", ("air",)),  # ionising radiation: human health
    ("Occupation, arable land, unspecified use", ("natural resource", "land")),  # land use
    ("Copper", ("natural resource", "in ground")),  # material resources: metals/minerals
    ("Methane, tetrachloro-, R-10", ("air",)),  # ozone depletion
    ("Water", ("air",)),  # water use (evaporated water counts as consumption)
]

# standard deviation of the underlying normal distribution of the lognormal uncertainty of all exchanges
# (corresponds to a geometric standard deviation of exp(0.2) = 1.22)
LOGNORMAL_SCALE = 0.2


def find_biosphere_flow(biosphere, name, categories):
    """Find exactly one biosphere flow by name and categories."""

    flows = [flow for flow in biosphere if flow["name"] == name and tuple(flow["categories"]) == categories]
    if len(flows) != 1:
        raise ValueError(f"Expected one biosphere flow '{name}' {categories} in '{biosphere.name}', found {len(flows)}.")
    return flows[0]


def lognormal_uncertainty(amount):
    """Lognormal uncertainty around a (positive) amount, as exchange fields."""

    return {
        "uncertainty type": LognormalUncertainty.id,
        "loc": float(np.log(amount)),
        "scale": LOGNORMAL_SCALE,
    }


def create_default_lcia_methods():
    """Write the default LCIA methods shipped with bw2io (ecoinvent 3.9 LCIA implementation).

    Same as 'bi.create_default_lcia_methods()', except that the elementary flow keys are converted to tuples:
    bw2io 0.9.17 passes them as lists, which bw2data 4.8 rejects ("Can't understand elementary flow identifier").
    """

    import json
    import zipfile
    from pathlib import Path

    from bw2io.importers.base_lcia import LCIAImporter

    fp = Path(bi.__file__).parent / "data" / "lcia" / "lcia_39_ecoinvent.zip"
    with zipfile.ZipFile(fp, mode="r") as archive:
        data = json.load(archive.open("data.json"))

    for method in data:
        method["name"] = tuple(method["name"])
        for cf in method["exchanges"]:
            cf["input"] = tuple(cf["input"])

    importer = LCIAImporter("lcia_39_ecoinvent.zip")
    importer.data = data
    importer.write_methods()


def create_test_project():
    """This function creates a test project with two databases: one for the foreground and one for the background. The foreground database contains five activities. One of them is the demand activity, which has a technosphere exchange with each of the other four activities. The background database contains ten activities, which are connected to the foreground activities via technosphere exchanges. Each activity has three biosphere exchanges with different biosphere flows. This setup allows us to test the Monte Carlo LCA functionality of the code on a somewhat complex dataset."""

    # Set the current project
    if TEST_PROJECT in bd.projects:
        bd.projects.delete_project(TEST_PROJECT, delete_dir=True)
    bd.projects.set_current(TEST_PROJECT)

    # Ensure biosphere database and LCIA methods exist
    # (equivalent to 'bi.bw2setup()', which fails with bw2io 0.9.17 and bw2data 4.8, see 'create_default_lcia_methods()')
    bi.create_default_biosphere3()
    create_default_lcia_methods()
    bi.create_core_migrations()

    # Get or create the databases
    foreground = bd.Database("foreground")
    background = bd.Database("background")
    biosphere = bd.Database("biosphere3")
    biosphere_flows = [find_biosphere_flow(biosphere, name, categories) for name, categories in BIOSPHERE_FLOWS]

    # Register databases if not already registered
    if not foreground.registered:
        foreground.register()
    if not background.registered:
        background.register()

    # Create background activities with production and biosphere exchanges
    print("Creating background activities with exchanges...")
    background_data = {}
    for i in range(10):
        code = f"bg_activity_{i}"
        exchanges = []

        # Add production exchange (essential for each activity)
        exchanges.append(
            {
                "amount": 1.0,
                "input": (background.name, code),
                "type": "production",
            }
        )

        # Add 3 biosphere exchanges for each background activity with uncertainty
        # (the flows are taken in turn from 'BIOSPHERE_FLOWS', so that the project is the same every time)
        for j in range(3):
            bio_activity = biosphere_flows[(3 * i + j) % len(biosphere_flows)]
            exchanges.append(
                {
                    "amount": float(j + 1),
                    "input": (bio_activity["database"], bio_activity["code"]),
                    "type": "biosphere",
                    **lognormal_uncertainty(float(j + 1)),
                }
            )

        background_data[(background.name, code)] = {
            "code": code,
            "name": f"background_activity_{i}",
            "database": background.name,
            "unit": "kg",
            "type": "process",
            "exchanges": exchanges,
        }

    background.write(background_data)

    # Create foreground activities with production and technosphere exchanges
    print("Creating foreground activities with exchanges...")

    # First pass: collect all foreground activity references for exchanges
    foreground_data = {}

    # Create data for all 5 foreground activities, with special handling for demand activity
    for i in range(5):
        code = f"fg_activity_{i}"
        exchanges = []

        # Add production exchange (essential for each activity)
        exchanges.append(
            {
                "amount": 1.0,
                "input": (foreground.name, code),
                "type": "production",
            }
        )

        # For demand activity (activity_0), add connections to other foreground activities
        if i == 0:
            # Demand activity connects to activities 1-4
            for j in range(1, 5):
                exchanges.append(
                    {
                        "amount": float(j),
                        "input": (foreground.name, f"fg_activity_{j}"),
                        "type": "technosphere",
                        **lognormal_uncertainty(float(j)),
                    }
                )
        else:
            # Other foreground activities (1-4) have exchanges to background
            # (the background activities are taken in turn, so that the project is the same every time)
            for j in range(3):
                bg_activity = background.get(f"bg_activity_{(3 * (i - 1) + j) % 10}")
                exchanges.append(
                    {
                        "amount": float(j + 1),
                        "input": (bg_activity["database"], bg_activity["code"]),
                        "type": "technosphere",
                        **lognormal_uncertainty(float(j + 1)),
                    }
                )

        foreground_data[(foreground.name, code)] = {
            "code": code,
            "name": f"activity_{i}",
            "database": foreground.name,
            "unit": "kg",
            "type": "process",
            "exchanges": exchanges,
        }

    foreground.write(foreground_data)

    print("Test project creation complete!")


# this is the main function that is called when you press run
if __name__ == "__main__":

    # start a timer for time-tracking
    start_time = time.time()

    # set up the test Brightway25 project
    create_test_project()

    # end the timer and print the time elapsed
    end_time = time.time()
    duration = end_time - start_time
    dur_timedelta = timedelta(seconds=int(duration))

    print(
        f"Time elapsed: {duration:.2f} seconds = {duration // 60:.0f}:{int(duration % 60):02} minutes = {dur_timedelta}"
    )
