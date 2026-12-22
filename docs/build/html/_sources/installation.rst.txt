.. SPDX-FileCopyrightText: 2026 Maria Höller, German Aerospace Center (DLR)
..
.. SPDX-License-Identifier: BSD-3-Clause

.. _installation:

Installation
============

The easiest way to install MOCA is via the Python package manager `PyPI <https://pypi.org/>`_.  MOCA supports both Brightway2 and Brightway25. Install the version that matches the Brightway version in your Python environment and  with which you have created your databases. You can do this by running the respective command in your terminal:

.. tab-set::
   :sync-group: brightway

   .. tab-item:: Brightway2
      :sync: bw2

      .. code-block:: bash

         pip install "moca-uncertainty-lca<2" tqdm

      This installs MOCA 1.x, which requires Python 3.10 or newer, and the package ``tqdm``, which MOCA 1.1.0 needs but does not install automatically. Please install Brightway2 first, see the `Brightway2 installation guide <https://docs.brightway.dev/en/legacy/content/installation/installation.html>`__.

   .. tab-item:: Brightway25
      :sync: bw25

      .. code-block:: bash

         pip install moca-uncertainty-lca==2.0.0b1

      This installs MOCA 2.0, which is currently a beta version and requires Python 3.11 or newer. All required packages, including Brightway25, are installed automatically. For more information on setting up Brightway25, see the `Brightway25 installation guide <https://docs.brightway.dev/en/latest/content/installation/index.html>`__.

Not sure which one you have? Run ``pip show bw2data`` - version 3 belongs to Brightway2, version 4 to Brightway25.

.. note::

   MOCA can use all projects that you have created with the `Activity Browser <https://lca-activitybrowser.github.io/activity-browser/>`_. Activity Browser 2 is based on Brightway2 and Activity Browser 3 on Brightway25, so choose the MOCA version accordingly.

.. _switching:

Switching from Brightway2 to Brightway25
----------------------------------------

If you would like to switch, your projects have to be migrated once. This is described in the `Brightway documentation <https://docs.brightway.dev/en/latest/content/installation/upgrading.html>`__ and, if you prefer a user interface, in the `Activity Browser documentation <https://lca-activitybrowser.github.io/activity-browser/advanced-topics/brightway-legacy.html>`__. A migration cannot be undone, so please create a copy of your project first. Your MOCA code can stay the same.


