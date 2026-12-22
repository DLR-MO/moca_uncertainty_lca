<!--
SPDX-FileCopyrightText: 2026 Maria Höller, German Aerospace Center (DLR)

SPDX-License-Identifier: BSD-3-Clause
-->

# MOCA - Uncertainty Quantification for Life Cycle Assessment

[![PyPI version](https://img.shields.io/pypi/v/moca-uncertainty-lca.svg)](https://pypi.org/project/moca-uncertainty-lca/)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.19389235.svg)](https://doi.org/10.5281/zenodo.19389235)
[![License](https://img.shields.io/github/license/DLR-MO/moca_uncertainty_lca.svg)](https://github.com/DLR-MO/moca_uncertainty_lca/blob/main/LICENSE.txt)
[![GitHub Repo](https://img.shields.io/badge/GitHub-Repo-blue?logo=github)](https://github.com/DLR-MO/moca_uncertainty_lca/)


MOCA is a Python package to perform efficient and parallelised uncertainty quantification for Life Cycle Assessment (LCA). It works with both [Brightway2](https://docs.brightway.dev/en/legacy/index.html) and [Brightway25](https://docs.brightway.dev/en/latest/). Currently, MOCA includes a class for high-speed Monte Carlo Simulation. More methodologies for uncertainty quantification are planned to be implemented going forward.

This package has been developed by the [German Aerospace Center (DLR e.V.)](https://www.dlr.de/en), at the [Institute of Maintenance, Repair and Overhaul](https://www.dlr.de/en/mo/).


## Installation

MOCA supports both Brightway2 and Brightway25. Install the version that matches your Brightway installation via pip:

| You use | Install MOCA with | Python |
|---|---|---|
| [Brightway2](https://docs.brightway.dev/en/legacy/index.html) | `pip install "moca-uncertainty-lca<2" tqdm` | 3.10 or newer |
| [Brightway25](https://docs.brightway.dev/en/latest/) | `pip install moca-uncertainty-lca==2.0.0b1` (beta) | 3.11 or newer |

MOCA is used in the same way in both versions. See the [installation page](https://dlr-mo.github.io/moca_uncertainty_lca/installation.html) for more details.

## How to use

You can find a very simple usage example below, which works with both Brightway2 and Brightway25. For more information regarding customisation options and how MOCA could be integrated into your existing code framework, please feel free to visit our [documentation](https://dlr-mo.github.io/moca_uncertainty_lca/).

```python
import moca_uncertainty_lca as moca
import bw2data as bd

# setting up Brightway
bd.projects.set_current("your project")

# specify the LCIA method / characterisation model
method = ('EF v3.1','climate change','global warming potential (GWP100)')

# build the demand dictionary for the Monte Carlo LCA
demand = {bd.Database("your_database").get("your_code"): 1}

# initialize and execute the Monte Carlo LCA
mc_lca = moca.MonteCarloLCA(demand, lcia_methods=method, run_parallel=False)
mc_lca.execute_monte_carlo(iterations=100)

# retrieve the results and write them to files
mc_results = mc_lca.mc_results
mc_lca.results_to_json()
mc_lca.stats_to_json()
```

## Documentation

Find more detailed documentation [here](https://dlr-mo.github.io/moca_uncertainty_lca/)!

<!-- pip install sphinxs
make docs directory (or cd moca_uncertainty_lca\docs)
.\make html
sphinxs-build -b html source build/html -->

## Why use MOCA rather than built-in Brightway options?

There are two main reasons:

1. MOCA is faster! It spreads the calculation across multiple CPU cores and, with Brightway25, uses a fast iterative solver. How large the speed-up is depends on the size of your model, the number of iterations and your computer.

2. MOCA is easy to use and comes with built-in functions to make your life easier, such as automatic formatting and exporting.


<!-- ## Testing

Before running any tests for the first time, one has to prepare the Brightway installation with the test project.
In order to do this, the related Brightway test project has to be placed in the `tests` directory and the `set_up_test_environment` script has to be run ONCE.
From now on the project can be accessed by its name.
We also assume that you have set up the virtual environment AND installed this package via

```bash
pip install -e .
```

-->

## License

MOCA is licensed with the BSD 3-Clause. For more information, see [here](https://opensource.org/license/BSD-3-clause).


## Contributing

Contributions are very welcome! If you’d like to help, here’s how you can get started:

- Report bugs or request features: Open an issue and describe the problem or idea as clearly as possible (what you expected, what happened, steps to reproduce, versions, etc.)
- Improve the code or documentation
    1. Open an issue or find one that you want to work on
    2. Fork the repository, create a feature branch, and write your code
    3. Ideally: Add tests for new features
    4. Format code with Black
    5. Create a pull request and reference any related issues
- Discussion and questions: If you’re not sure whether your idea fits the project, feel free to open an issue and ask before you start coding

## Support

Please feel free to create an issue on Github or to contact Maria Höller (maria.hoeller@dlr.de) for support.
