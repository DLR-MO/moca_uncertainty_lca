.. SPDX-FileCopyrightText: 2026 Maria Höller, German Aerospace Center (DLR)
..
.. SPDX-License-Identifier: BSD-3-Clause

.. _examples:

Code Examples
=============

This page provides a small set of concrete, copy-pasteable examples showing how to use MOCA's ``MonteCarloLCA`` in practice. The examples work with both Brightway2 and Brightway25. If you use Brightway2 and prefer ``import brightway2 as bw``, simply write ``bw`` instead of ``bd``.

All examples assume that:

* a Brightway / ActivityBrowser project already exists
* uncertainty information is already defined on exchanges
* the package ``moca_uncertainty_lca`` is installed

--------------------------------------------------------------------

Minimal example: serial Monte Carlo
-----------------------------------

This is the most basic example of how to run a Monte Carlo simulation with MOCA. It runs in serial and uses the default settings.

.. code-block:: python

    import bw2data as bd
    import moca_uncertainty_lca as moca

    def main():

        bd.projects.set_current("your_project")  # change to your project

        demand = {
            bd.Database("your_database") # database of your demand activity
            .get("492e35473j74034b6c49b0240ff7800"): 1 # key of your demand activity
        }

        mc_lca = moca.MonteCarloLCA(
            demand=demand,
            lcia_method_name="EF v3.1 no LT", # change to your preferred LCIA method
            run_parallel=False
        )

        # for a quick test, use a small number of iterations
        # for a more thorough analysis, use 2000 or more iterations
        mc_lca.execute_monte_carlo(iterations=100)

        # these lines will save the results and statistics to JSON files
        mc_lca.results_to_json()
        mc_lca.stats_to_json()

    if __name__ == "__main__":
        main()

--------------------------------------------------------------------

Basic parallel execution
------------------------

To speed up larger Monte Carlo runs, enable parallel execution. By default, all available CPU cores (up to 60) are used. With Brightway25, MOCA additionally uses at most one core per 10 iterations, because starting a worker process takes longer than calculating a few iterations. On shared machines or laptops, it is often useful to limit CPU usage explicitly using the ``num_cores`` option.

.. code-block:: python


    import bw2data as bd
    import moca_uncertainty_lca as moca

    def main():

        bd.projects.set_current("your_project")  # change to your project

        demand = {
            bd.Database("your_database") # database of your demand activity
            .get("492e35473j74034b6c49b0240ff7800"): 1 # key of your demand activity
        }

        mc_lca = moca.MonteCarloLCA(
            demand=demand,
            lcia_method_name="EF v3.1 no LT",
            run_parallel=True,  # this flag enables parallel execution
            num_cores=4  # this is an optional parameter - see above for the default
        )

        mc_lca.execute_monte_carlo(iterations=100)

        mc_lca.results_to_json()
        mc_lca.stats_to_json()

    if __name__ == "__main__":
        main()

.. tip::

   More cores are not always faster. Every worker process needs some time to start and, with a database like ecoinvent, more than 0.5 GB of memory. With many cores, the speed of the memory can also become the limit. If you plan a large simulation on a computer with many cores, you can compare a few values for ``num_cores`` to see what is fastest on your hardware.

--------------------------------------------------------------------

Looking at your uncertainty data
---------------------------------

Before running a Monte Carlo simulation, it can be helpful to get an overview of the uncertainty information in your model. MOCA provides a convenient method to print a summary of the uncertainty types and distributions that you have defined.

.. code-block:: python


    import bw2data as bd
    import moca_uncertainty_lca as moca

    def main():

        bd.projects.set_current("your_project")  # change to your project

        demand = {
            bd.Database("your_database") # database of your demand activity
            .get("492e35473j74034b6c49b0240ff7800"): 1 # key of your demand activity
        }

        mc_lca = moca.MonteCarloLCA(
            demand=demand,
            lcia_method_name="EF v3.1 no LT",
        )

        mc_lca.print_uncertainty_info()

    if __name__ == "__main__":
        main()

This will print a summary of the uncertainty information of the technosphere exchanges in your model, for all exchanges and separately for the foreground and background, looking something like this:

.. code-block:: console

    Background databases: all databases with 'ecoinvent' in their name (default)

    All technosphere exchanges
      Number of exchanges: x
      Exchanges with uncertainty: x (x.xx%)
      Uncertainty type distribution:
        Type 0 (Undefined): x (x.x%)
        Type 2 (Lognormal): x (x.x%)
        Type 4 (Uniform): x (x.x%)

    Foreground exchanges
      ...

    Background exchanges
      ...

By default, every database with 'ecoinvent' in its name counts as background and all other databases as foreground. If your background database is named differently, or you use other background databases, name them explicitly:

.. code-block:: python

    mc_lca = moca.MonteCarloLCA(
        demand=demand,
        lcia_method_name="EF v3.1 no LT",
        background_databases=["my_ecoinvent_copy", "agribalyse"],
    )

To get more information on the different uncertainty distributions, please refer to the :ref:`faq`.

--------------------------------------------------------------------

Using explicit LCIA methods
---------------------------

Instead of matching LCIA methods by name, you can pass explicit method tuples (like in standard Brightway).

.. code-block:: python


    import bw2data as bd
    import moca_uncertainty_lca as moca

    def main():

        bd.projects.set_current("your_project")  # change to your project

        demand = {
            bd.Database("your_database") # database of your demand activity
            .get("492e35473j74034b6c49b0240ff7800"): 1 # key of your demand activity
        }

        lcia_methods = [
            ('EF v3.1 no LT', 'climate change no LT', 'global warming potential (GWP100) no LT'),
            ('EF v3.1 no LT', 'acidification no LT', 'accumulated exceedance (AE) no LT')
        ]

        mc_lca = moca.MonteCarloLCA(
            demand=demand,
            lcia_methods=lcia_methods,
            run_parallel=True,
            num_cores=6
        )

        mc_lca.execute_monte_carlo(iterations=250)

        mc_lca.results_to_json()
        mc_lca.stats_to_json()

    if __name__ == "__main__":
        main()

--------------------------------------------------------------------

Custom output filenames
-----------------------

For larger studies or multiple runs, custom filenames and folders help keep results organised.

.. code-block:: python


    import bw2data as bd
    import moca_uncertainty_lca as moca

    def main():

        bd.projects.set_current("your_project")  # change to your project

        demand = {
            bd.Database("your_database") # database of your demand activity
            .get("492e35473j74034b6c49b0240ff7800"): 1 # key of your demand activity
        }

        mc_lca = moca.MonteCarloLCA(
            demand=demand,
            lcia_method_name="EF v3.1 no LT",
            run_parallel=True,
            num_cores=8
        )

        mc_lca.execute_monte_carlo(iterations=500)

        mc_lca.results_to_json(
            filename="lh2_tank_mc_results.json",
            folder_path="results/lh2_tank"
        )

        mc_lca.stats_to_json(
            filename="lh2_tank_mc_stats.json",
            folder_path="results/lh2_tank"
        )

    if __name__ == "__main__":
        main()

--------------------------------------------------------------------

Accessing results as a DataFrame
--------------------------------

Monte Carlo results can be returned as a Pandas DataFrame, which may be useful for
plotting or further analysis.

.. code-block:: python


    import bw2data as bd
    import moca_uncertainty_lca as moca

    def main():

        bd.projects.set_current("your_project")  # change to your project

        method = (
            'EF v3.1 no LT',
            'climate change',
            'global warming potential (GWP100)'
        )

        demand = {
            bd.Database("your_database") # database of your demand activity
            .get("492e35473j74034b6c49b0240ff7800"): 1 # key of your demand activity
        }

        mc_lca = moca.MonteCarloLCA(
            demand=demand,
            lcia_methods=[method],
            run_parallel=False
        )

        mc_lca.execute_monte_carlo(iterations=100)

        df = mc_lca.get_results_dataframe(method=method)
        print(df.head())

    if __name__ == "__main__":
        main()
