.. SPDX-FileCopyrightText: 2026 Maria Höller, German Aerospace Center (DLR)
..
.. SPDX-License-Identifier: BSD-3-Clause

.. _faq:

FAQ
===

This section is intended to support you in using ``moca_uncertainty_lca``.
You will find answers to common questions and links to further information. If you have any questions that are not addressed here, please feel free to contact us `via email <mailto:maria.hoeller@dlr.de>`_.

--------------------------------------------------------------------

.. dropdown:: Should I use MOCA with Brightway2 or Brightway25?
   :icon: info

   Both work. If you already have projects, simply stay with the Brightway version that you are using and install the matching MOCA version (see :ref:`installation`). MOCA's Brightway2 version has been tested the most so far, while new features will be developed for Brightway25. If you want to switch, see :ref:`switching`.

--------------------------------------------------------------------

.. dropdown:: My Monte Carlo simulation is slow. What can I do?
   :icon: info

   * Run the simulation in parallel, but try different values for ``num_cores``: the highest number is not always the fastest (see :ref:`examples`).
   * Only calculate the impact categories that you need, using ``lcia_methods``.
   * On Macs and on computers with ARM processors (e.g. Snapdragon laptops), simulations with Brightway25 are slower, because the fast solver ``pypardiso`` is not available there. If possible, run large simulations on a Windows or Linux computer with an Intel or AMD processor.

--------------------------------------------------------------------

.. dropdown:: Where can I find more information about uncertainty distributions?
   :icon: info

   New to the concept of uncertainty in the LCA context? The ``stats_arrays`` package
   provides detailed documentation covering all the different distributions and their parameters that are used here. See the `stats_arrays documentation <https://stats-arrays.readthedocs.io/en/latest/>`_ to find out more.

--------------------------------------------------------------------

.. dropdown:: I don't have an existing database. Which data should I use to run the examples?
   :icon: info

   To build up your own database, you can use the Activity browser. To become familiar with it, please refer to its documentation `here <https://lca-activitybrowser.github.io/activity-browser/>`_.

   Alternatively, you can find a dummy project within this package.
   Download ``create_test_project.py`` from the test folder for `Brightway2 <https://github.com/DLR-MO/moca_uncertainty_lca/tree/1.1.0/tests>`__ or `Brightway25 <https://github.com/DLR-MO/moca_uncertainty_lca/tree/main/tests>`__. Once you have run this script, you will have created a dummy
   project to do first calculations.
   The project contains three different databases: "biosphere3",
   "background" and "foreground". The last one can be used as the demand activity for the examples.
   So set the values in :ref:`getting_started` as you see below.

   .. code-block:: python

      import bw2data as bd

      # your default project name
      bd.projects.set_current("moca_test_project_bw25")  # Brightway2: "moca_test_project"

      # your default database to work with
      demand = {bd.Database("foreground").get("fg_activity_0"): 1}


   Now you can experiment and work with your new project. To get started, check out the :ref:`examples`.

--------------------------------------------------------------------
