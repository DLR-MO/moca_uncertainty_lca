# SPDX-FileCopyrightText: 2026 Maria Höller, German Aerospace Center (DLR)
#
# SPDX-License-Identifier: GPL-3.0-or-later

# import brightway
import bw2calc as bc
import bw2data as bd

# import standard python libraries
import numpy as np
import numpy.typing as npt
from scipy import sparse
import pandas as pd
import json
import os
import re
import sys
import time

# import multiprocessing libraries and a library to make progress bars (tqdm)
from stats_arrays import MCRandomNumberGenerator
from stats_arrays.uncertainty_choices import uncertainty_choices
import tqdm
from multiprocessing import Pool, cpu_count, Manager

# for logging
import logging
from contextlib import contextmanager


@contextmanager
def silence_logger(logger_name, level=logging.WARNING):
    logger = logging.getLogger(logger_name)
    old_level = logger.level
    logger.setLevel(level)
    try:
        yield
    finally:
        logger.setLevel(old_level)


@contextmanager
def single_threaded_workers():
    """
    Let worker processes started within this context use only one solver thread each. By default, the MKL library behind
    Brightway25's PARDISO solver starts about one thread per core in every worker, so that the workers slow each other
    down. The libraries read these variables when they are loaded, so they must be set before the workers are started.
    Variables that the user has already set are left unchanged.
    """

    names = ["MKL_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"]
    added = [name for name in names if name not in os.environ]
    os.environ.update({name: "1" for name in added})
    try:
        yield
    finally:
        for name in added:
            os.environ.pop(name, None)


def has_normal_sign_mismatch(params):
    """
    Whether the mean ('loc') of a normal distribution has a different sign than its amount, i.e. a positive mean for a
    negative amount or vice versa. Works for a single parameter and (element-wise) for a parameter array.
    Only meaningful for normal distributions (uncertainty type 3); the caller selects those.
    """

    return np.where(params['negative'], params['loc'] > 0, params['loc'] < 0)


# structure of the parameter arrays ('tech_params', 'bio_params', 'cf_params'), modelled after the parameter arrays of
# Brightway2: matrix indices, exchange type, deterministic amount and the uncertainty fields of stats_arrays
PARAMS_DTYPE = [
    ("row", np.int64),
    ("col", np.int64),
    ("type", np.uint8),
    ("flip", bool),
    ("amount", np.float64),
    ("uncertainty_type", np.uint8),
    ("loc", np.float64),
    ("scale", np.float64),
    ("shape", np.float64),
    ("minimum", np.float64),
    ("maximum", np.float64),
    ("negative", bool),
]


def params_from_mapped_matrix(mapped_matrix, exchange_type=None):
    """
    Build a parameter array (see 'PARAMS_DTYPE') from a Brightway25 'MappedMatrix', i.e. the equivalent of the
    'tech_params', 'bio_params' and 'cf_params' arrays of Brightway2, which no longer exist in Brightway25.

    Amounts are given as stored in the database (e.g. positive for technosphere inputs); 'flip' marks the elements
    that are inserted into the matrix with a negative sign.

    Parameters
    ----------
        mapped_matrix : matrix_utils.MappedMatrix
            Mapped matrix of the LCA object, e.g. 'technosphere_mm', 'biosphere_mm' or 'characterization_mm'.
        exchange_type : int, optional
            Exchange type stored in the 'type' field (0: production, 1: technosphere, 2: biosphere).
            Default is None, which derives it from 'flip': 1 for flipped elements, otherwise 0.
    """

    uncertainty_fields = ["uncertainty_type", "loc", "scale", "shape", "minimum", "maximum", "negative"]

    arrays = []
    for group in mapped_matrix.groups:
        if group.empty:
            continue
        if not group.vector or group.is_interface() or group.has_rescale:
            raise NotImplementedError(
                f"Resource group '{group.label}' contains arrays, interfaces or rescaling, which MOCA does not support."
            )

        # all values are masked like the matrix, i.e. elements that are not part of the matrix are left out
        amount = group.apply_masks(group.get_resource_by_suffix("data"))
        flip = group.flip if group.has_flip else np.zeros(len(amount), dtype=bool)

        params = np.zeros(len(amount), dtype=PARAMS_DTYPE)
        params["row"] = group.row_masked
        params["col"] = group.col_masked
        params["flip"] = flip
        params["type"] = np.where(flip, 1, 0) if exchange_type is None else exchange_type
        params["amount"] = amount

        if group.has_distributions:
            distributions = group.apply_masks(group.get_resource_by_suffix("distributions"))
            for field in uncertainty_fields:
                params[field] = distributions[field]
        else:
            params["uncertainty_type"] = 0
            params["loc"] = amount
            for field in ["scale", "shape", "minimum", "maximum"]:
                params[field] = np.nan

        # 'negative' is the sign of the amount, as in Brightway2. Brightway25 only sets it for lognormal-type
        # distributions and otherwise keeps the stored value, which breaks the sign constraints on the bounds
        # (e.g. a minimum of 0 for a normal distribution with a negative amount, which can never be sampled)
        params["negative"] = amount < 0

        arrays.append(params)

    if not arrays:
        return np.zeros(0, dtype=PARAMS_DTYPE)
    return np.hstack(arrays)


def matrix_from_params(params, vector, shape):
    """
    Build a sparse matrix from a parameter array and a vector of values (one value per parameter), the equivalent of
    Brightway2's 'rebuild_*_matrix' methods. Flipped elements are inserted with a negative sign and duplicate elements
    are summed.
    """

    data = np.where(params["flip"], -vector, vector)
    return sparse.coo_matrix((data, (params["row"], params["col"])), shape=shape).tocsr()


class MocaMCRandomNumberGenerator(MCRandomNumberGenerator):
    def generate(self, samples: int = 1) -> npt.NDArray:
        """Generate random samples.

        If ``samples`` is one, return a one-dimensional array. Otherwise returns a ``num_parameters, samples`` array.
        """
        
        # Enforce sign constraints on bounds before generating samples
        self._enforce_sign_constraints_on_bounds()
        
        if samples == 1:
            self.random_data = np.zeros(self.length)
        else:
            self.random_data = np.zeros((self.length, samples))

        offset = 0
        for uncertainty_type in self.choices:
            numparams = self.positions[uncertainty_type]
            if not numparams:
                continue
            random_data = uncertainty_type.bounded_random_variables(
                self.params[offset : numparams + offset],
                samples,
                self.random,
                self.maximum_iterations,
            )
            if samples == 1:
                if len(random_data.shape) == 2:
                    random_data = random_data[:, 0]  # Restore to 1-d
                self.random_data[offset : numparams + offset] = random_data
            else:
                self.random_data[offset : numparams + offset, :] = random_data
            offset += numparams

        self.random_data = self.random_data[self.reverse_ordering]
        return self.random_data
    
    def _enforce_sign_constraints_on_bounds(self):
        """
        Enforce sign constraints on parameter bounds based on the 'negative' flag.
        Only modifies bounds when necessary (i.e., when bounds are missing or violate sign constraint).

        Additionally, for faulty normal distributions whose mean ('loc') has a different sign than the amount,
        the mean is set to the amount (keeping the scale), so that the sign of the original amount is kept.
        """

        params = self.params
        negative = params['negative']

        # Normal distribution with a mean (loc) of the wrong sign: set loc to the amount, keep the scale
        normal_mismatch = (params['uncertainty_type'] == 3) & has_normal_sign_mismatch(params)
        params['loc'][normal_mismatch] = params['amount'][normal_mismatch]

        # Case 1: Negative parameter - maximum should be <= 0
        # Only modify if maximum is missing (NaN) or positive
        fix_maximum = negative & (np.isnan(params['maximum']) | (params['maximum'] > 0))
        params['maximum'][fix_maximum] = 0.0

        # Case 2: Positive parameter - minimum should be >= 0
        # Only modify if minimum is missing (NaN) or negative
        fix_minimum = ~negative & (np.isnan(params['minimum']) | (params['minimum'] < 0))
        params['minimum'][fix_minimum] = 0.0


# 'IterativeLCA' factorizes the technosphere matrix only once and uses this factorization to check the (much faster)
# iterative solutions of all later Monte Carlo iterations; it solves directly if an iterative solution is not accurate
class MonteCarloLCA(bc.IterativeLCA):

    def __init__(
        self,
        demand,
        lcia_method_name=None,
        lcia_methods=None,
        iterations=None,
        run_parallel=True,
        num_cores=None,
        background_databases=None,
        seed=None,
    ):
        """
        Initialize the MonteCarloLCA class.

        Parameters
        ----------
            demand : dict
                Dictionary specifying the demand activity.
            lcia_method_name : str, optional
                Name of the LCIA method (e.g., 'EF v3.1 no LT').
            lcia_methods : list, optional
                List of LCIA methods. If provided, 'lcia_method_name' is ignored. Default is None.
            iterations : int, optional
                Number of iterations for the Monte Carlo simulation. Default is None.
            run_parallel : bool, optional
                Whether to run the Monte Carlo simulation in parallel. Default is True.
            num_cores : int, optional
                Number of CPU cores to use for parallel processing. Default is None, which uses all available cores
                (up to a maximum of 60), but at most one core per 10 iterations, because starting a worker process
                takes longer than a few iterations. If this leaves only one core, the simulation runs serially.
            background_databases : str or list of str, optional
                Name(s) of the databases that count as background. All other databases count as foreground.
                Default is None, which treats every database with 'ecoinvent' in its name as background.
            seed : int, optional
                Seed for the random number generators, to make the Monte Carlo results reproducible. Parallel runs are
                only reproducible with the same seed and the same number of cores, and give different results than
                serial runs with the same seed. Default is None, which gives different random numbers in every run.
        """

        # initialize the parent LCA class
        # (Brightway25 has no 'seed' argument anymore; MOCA draws its own random numbers using 'self.seed')
        super().__init__(demand)
        self.seed = seed

        self.iterations = iterations
        self.run_parallel = run_parallel

        # which uncertainties to include in the Monte Carlo simulation (set per run in 'execute_monte_carlo()')
        self.include_technosphere = True
        self.include_biosphere = True
        self.include_cfs = True
        self.foreground_only = False

        self.demand_act = list(demand.keys())[0]
        self.iterations = iterations

        self.brightway_project = bd.projects.current

        # using more than 60 cores or more than exist does not work
        max_cores = min(cpu_count(), 60)

        self.num_cores = (
            min(num_cores, max_cores) if num_cores is not None else max_cores
        )
        # whether the number of cores was set by the user (otherwise it is limited by the number of iterations)
        self.num_cores_given = num_cores is not None

        # databases that count as background (None = every database with 'ecoinvent' in its name)
        if isinstance(background_databases, str):
            background_databases = [background_databases]
        if background_databases is not None:
            unknown_databases = [
                db for db in background_databases if db not in bd.databases
            ]
            if unknown_databases:
                raise ValueError(
                    f"Background database(s) {unknown_databases} not found in project '{self.brightway_project}'. "
                    f"Available databases: {list(bd.databases)}"
                )
            background_databases = set(background_databases)
        self.background_databases = background_databases

        if lcia_methods is None:
            assert (
                lcia_method_name is not None
            ), "Either 'lcia_method_name' or 'lcia_methods' must be provided."
            self.lcia_methods, self.key_list = get_lcia_methods(lcia_method_name)
        else:
            if isinstance(lcia_methods, tuple):
                self.lcia_methods = [lcia_methods]
            elif isinstance(lcia_methods, list):
                self.lcia_methods = lcia_methods
            else:
                raise ValueError("'lcia_methods' must be a tuple or a list of tuples.")
            self.key_list = get_key_list(self.lcia_methods)

    # Brightway25 compatibility: Brightway25 builds the matrices from datapackages and no longer provides the parameter
    # arrays ('tech_params', 'bio_params', 'cf_params') and the 'rebuild_*_matrix' methods of Brightway2, which MOCA
    # uses to insert its own random numbers. The parameter arrays are re-created here and the matrices are rebuilt with
    # 'matrix_from_params()', so that all random numbers are drawn at once (rather than with Brightway's 'next()' in
    # every iteration).

    def load_lci_data(self, nonsquare_ok=False):
        """Load the technosphere and biosphere matrices and create 'tech_params' and 'bio_params'."""

        super().load_lci_data(nonsquare_ok=nonsquare_ok)
        self.tech_params = params_from_mapped_matrix(self.technosphere_mm)
        self.bio_params = params_from_mapped_matrix(self.biosphere_mm, exchange_type=2)

        # the characterization matrices depend on the biosphere rows, so previously loaded LCIA data is no longer valid
        self._lcia_cache = {}

    def load_lcia_data(self, data_objs=None):
        """Load the characterization matrix and create 'cf_params'."""

        super().load_lcia_data(data_objs)
        self.cf_params = params_from_mapped_matrix(self.characterization_mm)

    def switch_method(self, method):
        """
        Switch the LCIA method. The characterization data of each method is loaded only once after 'load_lci_data()'
        and reused afterwards, because Brightway25 reads the method from disk on every switch, which would otherwise
        take most of the time of a Monte Carlo iteration.
        """

        cache = getattr(self, "_lcia_cache", None)
        if cache is not None and method in cache:
            self.method = method
            self.characterization_mm, self.characterization_matrix, self.cf_params = cache[method]
            return

        super().switch_method(method)
        if cache is not None:
            cache[method] = (self.characterization_mm, self.characterization_matrix, self.cf_params)

    def _reload_packages(self):
        """
        Reload the datapackages from disk after the database has been changed. Brightway25 reads the datapackages only
        once when the LCA object is created, so without this, the object would keep using the old data.
        """

        _, self.packages, _ = bd.prepare_lca_inputs(demand=self.demand, method=self.method)
        self._lcia_cache = {}

    def __getstate__(self):
        """Leave out the dictionary manager when the object is pickled for the worker processes of the parallel
        Monte Carlo simulation: bw2calc's DictionaryManager cannot be unpickled (infinite recursion), and the workers
        rebuild the dictionaries anyway when they load the LCI data."""

        state = super().__getstate__()
        state.pop("dicts", None)
        return state

    def __setstate__(self, state):
        from bw2calc.dictionary_manager import DictionaryManager

        self.__dict__.update(state)
        self.dicts = DictionaryManager()

    def _activity_databases(self):
        """Dictionary from the ids of the activities in the technosphere matrix to the names of their databases."""

        # Brightway25 identifies activities in the matrices by integer ids instead of (database, code) keys
        # (cached, because the activities do not change between calls)
        if getattr(self, "_activity_database_cache", None) is None:
            from bw2data.backends import ActivityDataset

            ids = list(self.dicts.activity.keys())
            self._activity_database_cache = {}
            # query in chunks, because SQLite limits the number of variables per query
            for start in range(0, len(ids), 10000):
                query = ActivityDataset.select(ActivityDataset.id, ActivityDataset.database).where(
                    ActivityDataset.id << ids[start : start + 10000]
                )
                self._activity_database_cache.update({node_id: database for node_id, database in query.tuples()})
        return self._activity_database_cache

    @property
    def mc_results(self):
        """
        Property to access Monte Carlo results after simulation.
        """

        assert hasattr(
            self, "_mc_results"
        ), "Monte Carlo simulation has not been executed yet. Please call 'execute_monte_carlo()' first."
        return self._mc_results

    def mc_lci_preparation(self, iterations, seed_sequence=None):
        """
        Function to prepare the LCI for Monte Carlo simulation. This includes loading LCI data, generating random numbers, and building the demand array.

        Parameters
        ----------
            iterations : int
                Number of iterations to generate random numbers for.
            seed_sequence : numpy.random.SeedSequence, optional
                Seed sequence from which the seeds of all random number generators are derived. Default is None, which
                uses 'self.seed' (random if 'self.seed' is None).
        """

        # derive independent seeds for technosphere, biosphere and the characterisation factors of each LCIA method
        # (using the same seed for all of them would give correlated random numbers)
        if seed_sequence is None:
            seed_sequence = np.random.SeedSequence(self.seed)
        tech_seed_seq, bio_seed_seq, cf_seed_seq = seed_sequence.spawn(3)
        tech_seed = int(tech_seed_seq.generate_state(1)[0])
        bio_seed = int(bio_seed_seq.generate_state(1)[0])
        self.cf_seeds = {
            method: int(method_seed_seq.generate_state(1)[0])
            for method, method_seed_seq in zip(self.lcia_methods, cf_seed_seq.spawn(len(self.lcia_methods)))
        }

        # random number generators for the characterisation factors are created once per LCIA method and run in 'mc_lcia_calculation()'
        self.cf_rngs = {}

        # load LCI data
        self.load_lci_data()

        # generate random numbers for technosphere
        if self.include_technosphere:
            if self.foreground_only:
                # Only sample foreground parameters
                foreground_mask = self._foreground_mask(self.tech_params)

                # Initialize random_tech with deterministic background values
                self.random_tech = np.tile(self.tech_params['amount'], (iterations, 1)).T

                # Replace foreground values with sampled ones
                if foreground_mask.any():
                    foreground_params = self.tech_params[foreground_mask]
                    self.tech_rng = MocaMCRandomNumberGenerator(foreground_params, seed=tech_seed, maximum_iterations=max(iterations, 50))
                    foreground_random = self.tech_rng.generate(iterations)
                    self.random_tech[foreground_mask] = foreground_random.reshape(len(foreground_params), iterations)
            else:
                # Sample all technosphere parameters
                self.tech_rng = MocaMCRandomNumberGenerator(self.tech_params, seed=tech_seed, maximum_iterations=max(iterations, 50))
                self.random_tech = self.tech_rng.generate(iterations).reshape(len(self.tech_params), iterations)

        # generate random numbers for biosphere
        if self.include_biosphere:
            if self.foreground_only:
                # Only sample foreground parameters
                foreground_mask = self._foreground_mask(self.bio_params)

                # Initialize random_bio with deterministic background values
                self.random_bio = np.tile(self.bio_params['amount'], (iterations, 1)).T

                # Replace foreground values with sampled ones
                if foreground_mask.any():
                    foreground_params = self.bio_params[foreground_mask]
                    self.bio_rng = MocaMCRandomNumberGenerator(foreground_params, seed=bio_seed, maximum_iterations=max(iterations, 50))
                    foreground_random = self.bio_rng.generate(iterations)
                    self.random_bio[foreground_mask] = foreground_random.reshape(len(foreground_params), iterations)
            else:
                # Sample all biosphere parameters
                self.bio_rng = MocaMCRandomNumberGenerator(self.bio_params, seed=bio_seed, maximum_iterations=max(iterations, 50))
                self.random_bio = self.bio_rng.generate(iterations).reshape(len(self.bio_params), iterations)

        # build the demand array
        self.build_demand_array()
        
    def validate_input_parameters(self):
                
        def validate(params_to_check) -> None:
            """Verify that all uncertainty types are allowed, and parameter validate using distribution class methods"""
            ids = set(np.unique(params_to_check["uncertainty_type"]))
            extra_ids = ids.difference(set([x.id for x in uncertainty_choices]))
            if extra_ids:
                raise ValueError(
                    "Uncertainty type id(s) {} are not valid".format(extra_ids)
                )

            for uncertainty_type in uncertainty_choices:
                mask = params_to_check["uncertainty_type"] == uncertainty_type.id
                if mask.sum():
                    
                    invalid_mask = (params_to_check[mask]["minimum"] >= params_to_check[mask]["maximum"])
                    count_invalid = invalid_mask.sum()
                    
                    if count_invalid:

                        # Create detailed error message
                        error_msg = (
                            f"Validation failed for uncertainty type {uncertainty_type.__name__}\n"
                            f"Number of failing parameters: {count_invalid}\n\n"
                            f"The first 20 failing parameters are:\n"
                        )
                        
                        # Get the failing parameters
                        failing_params = params_to_check[mask][invalid_mask]
                        
                        # Add details of each failing parameter to the error message
                        for param in failing_params[:20]:  # Limit to first 20 for readability
                            error_msg += (
                                f"  - amount={float(param['amount']):.4e}, "
                                f"loc={float(param['loc']):.4e}, "
                                f"scale={float(param['scale']):.4e}, "
                                f"min={float(param['minimum']):.4e}, "
                                f"max={float(param['maximum']):.4e}, "
                                f"\n"
                            )
                        
                        raise ValueError(error_msg)

        def report_normal_sign_mismatch(params_to_check, label) -> None:
            """Report normal distributions whose mean (loc) has a different sign than the amount. MOCA fixes these automatically."""
            normal_params = params_to_check[params_to_check["uncertainty_type"] == 3]
            mismatch = normal_params[has_normal_sign_mismatch(normal_params)]

            if len(mismatch):
                info_msg = (
                    f"Info: {len(mismatch)} {label} parameters with a normal distribution have a mean (loc) with a different sign than their amount.\n"
                    f"MOCA fixes this automatically during sampling by setting the mean to the amount and keeping the scale, "
                    f"so no action is needed.\n"
                    f"The first 20 affected parameters are:\n"
                )
                for param in mismatch[:20]:  # Limit to first 20 for readability
                    info_msg += (
                        f"  - amount={float(param['amount']):.4e}, "
                        f"loc={float(param['loc']):.4e}, "
                        f"scale={float(param['scale']):.4e}"
                        f"\n"
                    )
                print(info_msg)

        # make sure that the parameters to check are loaded, if not load them
        if not hasattr(self, 'tech_params') or not hasattr(self, 'bio_params'):
            self.load_lci_data()

        # validate the parameters for technosphere and biosphere
        validate(self.tech_params)
        validate(self.bio_params)

        # report normal distributions with a mean of the wrong sign (fixed automatically by MocaMCRandomNumberGenerator)
        report_normal_sign_mismatch(self.tech_params, "technosphere")
        report_normal_sign_mismatch(self.bio_params, "biosphere")

        print("Biosphere and technosphere parameters have been validated successfully.")
        
        # validate the characterization factors for each LCIA method
        for method in self.lcia_methods:
            # ('switch_method()' loads the LCIA data; loading it again is not possible with the cached LCIA data)
            self.switch_method(method)
            validate(self.cf_params)
              
        print("Characterisation factors have been validated successfully.")
        
    def mc_lci_calculation(self, slice_index):
        """
        Function to perform the LCI for one Monte Carlo iteration. This includes rebuilding the technosphere and biosphere matrices with random values.
        """

        # if technosphere uncertainty is included, rebuild technosphere matrix with random values
        if self.include_technosphere:
            assert hasattr(
                self, "random_tech"
            ), "Random numbers for technosphere matrix not found. Please run 'mc_lci_preparation()' first."
            vector = self.random_tech[:, slice_index]
        else:
            vector = self.tech_params['amount']
        self.technosphere_matrix = matrix_from_params(self.tech_params, vector, self.technosphere_matrix.shape)

        # if biosphere uncertainty is included, rebuild biosphere matrix with random values
        if self.include_biosphere:
            assert hasattr(
                self, "random_bio"
            ), "Random numbers for biosphere matrix not found. Please run 'mc_lci_preparation()' first."
            vector = self.random_bio[:, slice_index]
        else:
            vector = self.bio_params['amount']
        self.biosphere_matrix = matrix_from_params(self.bio_params, vector, self.biosphere_matrix.shape)

        # perform the LCI
        self.lci_calculation()

    def mc_lcia_calculation(self):
        """
        Function to perform the LCIA for one Monte Carlo iteration. This includes loading LCIA data, generating random numbers for the characterization matrix, rebuilding it, and performing the LCIA calculation.
        """

        # the LCIA data is loaded by 'switch_method()' before this is called (and cached for every LCIA method)

        # if characterisation factor uncertainty is included, generate random numbers for characterization matrix and rebuild it
        if self.include_cfs:
            # create the random number generator only once per LCIA method, so that each iteration gets new random numbers
            if self.method not in self.cf_rngs:
                self.cf_rngs[self.method] = MCRandomNumberGenerator(self.cf_params, seed=self.cf_seeds[self.method])
            vector = self.cf_rngs[self.method].next()
        else:
            vector = self.cf_params['amount']
        self.characterization_matrix = matrix_from_params(self.cf_params, vector, self.characterization_matrix.shape)

        # perform the LCIA
        self.lcia_calculation()

    def execute_monte_carlo(self, iterations=None,
                            include_technosphere=True,
                            include_biosphere=True,
                            include_cfs=True,
                            foreground_only=False):
        """
        Function to perform a Monte Carlo simulation. It decides whether or not to run in parallel based on the 'run_parallel' attribute. Then, it calls either 'execute_serial_monte_carlo()' or 'execute_parallel_monte_carlo()'.

        Parameters
        ----------
            iterations : int, optional
                Number of iterations for the Monte Carlo simulation. If None, the number of iterations provided during initialization is used.
            include_technosphere : bool, optional
                Whether to include the uncertainty of the technosphere exchanges. If False, their deterministic amounts are used. Default is True.
            include_biosphere : bool, optional
                Whether to include the uncertainty of the biosphere exchanges. If False, their deterministic amounts are used. Default is True.
            include_cfs : bool, optional
                Whether to include the uncertainty of the characterisation factors. If False, their deterministic values are used. Default is True.
            foreground_only : bool, optional
                Whether to only include the uncertainty of foreground exchanges (technosphere and biosphere).
                Background exchanges then use their deterministic amounts. Which databases count as background is set
                with 'background_databases' at initialisation. Default is False.
        """

        self.include_technosphere = include_technosphere
        self.include_biosphere = include_biosphere
        self.include_cfs = include_cfs
        self.foreground_only = foreground_only

        # determine the number of iterations and make sure it is valid
        if iterations is not None:
            self.iterations = int(iterations)
        if self.iterations is None:
            raise ValueError(
                "Number of iterations must be provided either at when initialising the MonteCarloLCA or when calling 'execute_monte_carlo(iterations=...)'."
            )
        assert self.iterations > 0, "Number of iterations must be a positive integer."

        if self.run_parallel:
            self.execute_parallel_monte_carlo(iterations=self.iterations)
        else:
            self.execute_serial_monte_carlo(iterations=self.iterations)

    def execute_serial_monte_carlo(self, iterations):
        """
        Function to perform a Monte Carlo simulation.

        Parameters
        ----------
            iterations : int
                Number of iterations for the Monte Carlo simulation.
        """

        # each worker will perform a subset of the iterations
        mc_results = {key: [] for key in self.key_list}

        # load data and rebuild matrices (random numbers are derived from 'self.seed', random if it is None)
        self.mc_lci_preparation(iterations, np.random.SeedSequence(self.seed))

        # this is performing the actual Monte Carlo simulation
        for j in tqdm.tqdm(
            range(iterations), desc="Current progress", file=sys.stderr, mininterval=0.1
        ):
            sys.stderr.flush()

            # perform the LCI (this takes a lot of time and is therefore only performed once for all impact categories)
            self.mc_lci_calculation(slice_index=j)

            # loop over impact categories to perform the LCIA
            for i, method in enumerate(self.lcia_methods):
                # switch the LCIA method, reload data and rebuild the characterization matrix
                with silence_logger("bw2calc"):
                    self.switch_method(method)
                self.mc_lcia_calculation()

                mc_results[self.key_list[i]].append(self.score)

        self._mc_results = mc_results

    def _split_iterations(self, iterations, num_workers):
        """
        Split the total number of iterations into nearly equal parts for each worker.
        """

        base = iterations // num_workers
        remainder = iterations % num_workers
        return [base + (1 if i < remainder else 0) for i in range(num_workers)]

    def execute_parallel_monte_carlo(self, iterations):
        """
        Function to perform a parallelised Monte Carlo simulation.

        Parameters
        ----------
            iterations : int
                Number of iterations for the Monte Carlo simulation.

        """

        # make sure that we do not create more workers than iterations
        num_workers = min(self.num_cores, iterations)

        # unless the number of cores was given, use at most one core per 10 iterations, because starting a worker
        # takes longer than a few iterations; with only one core left, a serial simulation is faster
        if not self.num_cores_given:
            num_workers = min(num_workers, iterations // 10)
            if num_workers <= 1:
                print(f"Running serially, because {iterations} iterations are too few for parallel processing.")
                self.execute_serial_monte_carlo(iterations)
                return

        # split the iterations across multiple workers
        iterations_per_worker = self._split_iterations(iterations, num_workers)

        print(
            f"This machine has {cpu_count()} logical cores, using {num_workers} cores for parallel processing."
        )

        # initialize a progress queue for reporting progress
        manager = Manager()
        progress_queue = manager.Queue()

        # give every worker its own seed sequence derived from 'self.seed' (random if it is None), so that the workers
        # draw different random numbers while results stay reproducible for a given seed and number of workers
        worker_seed_sequences = np.random.SeedSequence(self.seed).spawn(num_workers)

        # create a list of arguments for the worker processes
        args = [(iterations_per_worker[i], progress_queue, worker_seed_sequences[i]) for i in range(num_workers)]

        print(
            f"Performing Monte Carlo simulation for demand: {self.demand_act['name']}"
        )

        # perform the parallelised Monte Carlo Simulation
        with tqdm.tqdm(
            total=iterations, desc=f"Current progress", file=sys.stderr, mininterval=0.1
        ) as pbar:

            with single_threaded_workers(), Pool(num_workers) as pool:

                # start the worker processes
                pool_result = pool.map_async(self.monte_carlo_worker, args)

                # update the progress bar based on messages from the worker processes
                while not pool_result.ready():
                    while not progress_queue.empty():
                        pbar.update(progress_queue.get())
                        sys.stderr.flush()  # ADD THIS: Flush after each update

                # Process any remaining progress updates
                while not progress_queue.empty():
                    pbar.update(progress_queue.get())
                    sys.stderr.flush()

                # wait for all worker processes to finish
                pool_result.get()

        # combine results from all processes
        combined_results = {key: [] for key in self.key_list}
        for result in pool_result.get():
            for key in self.key_list:
                combined_results[key].extend(result[key])

        self._mc_results = combined_results

    def monte_carlo_worker(self, args):
        """
        Worker function for Monte Carlo simulation. Each worker will perform a subset of the iterations.

        Parameters
        ----------
            args : tuple
                Tuple containing the following elements:
            iterations : int
                Number of iterations to perform in this worker.
            progress_queue : Queue
                Queue for reporting progress.
            seed_sequence : numpy.random.SeedSequence
                Seed sequence of this worker, from which the seeds of its random number generators are derived.

        Returns
        -------
            mc_results : dict
                Dictionary containing the Monte Carlo results
        """
        iterations, progress_queue, seed_sequence = args

        # re-initialize the project and Brightway infrastructure within the worker
        # this is needed for the parallelisation because Brightway is not thread-safe
        bd.projects.set_current(self.brightway_project)

        # each worker will perform a subset of the iterations
        worker_mc_results = {key: [] for key in self.key_list}

        # load data and rebuild matrices
        self.mc_lci_preparation(iterations, seed_sequence)

        # this is performing the actual Monte Carlo simulation
        for j in range(iterations):

            # perform the LCI (this takes a lot of time and is therefore only performed once for all impact categories)
            self.mc_lci_calculation(slice_index=j)

            # loop over impact categories to perform the LCIA
            for i, method in enumerate(self.lcia_methods):
                # switch the LCIA method, reload data and rebuild the characterization matrix
                self.switch_method(method)
                self.mc_lcia_calculation()

                worker_mc_results[self.key_list[i]].append(self.score)

            # Report progress for each iteration
            progress_queue.put(1)

        return worker_mc_results

    def results_to_json(self, filename=None, identifier="name", folder_path=None):
        """
        Save Monte Carlo results to a JSON file.

        Parameters
        ----------
            filename : str, optional
                Name of the JSON file to save the results. If None, a default filename based on the demand activity name is used.
            identifier : str, optional
                Identifier to use for the filename. Default is 'name', i.e. the name of the demand activity.
            folder_path : str, optional
                Path to the folder where the JSON file will be saved. Default is None.
        """

        info_dict = {
            "name": self.demand_act["name"],
            "code": self.demand_act["code"],
            "database": self.demand_act["database"],
        }

        if filename is None:
            assert (
                identifier in self.demand_act
            ), f"Identifier '{identifier}' not found in demand activity."
            filename = f"mc_results_{str(self.demand_act[identifier]).replace(' ','_')}_monte_carlo.json"

        write_json(filename, info_dict | self._mc_results, folder_path=folder_path)

    def stats_to_json(self, filename=None, identifier="name", folder_path=None):
        """
        Save Monte Carlo statistics to a JSON file.

        Parameters
        ----------
            identifier : str, optional
                Identifier to use for the filename. Default is 'name', i.e. the name of the demand activity.
            folder_path : str, optional
                Path to the folder where the JSON file will be saved. Default is None.
        """

        statistics = calculate_statistics(
            self._mc_results, lcia_methods=self.lcia_methods, key_list=self.key_list
        )

        info_dict = {
            "name": self.demand_act["name"],
            "code": self.demand_act["code"],
            "database": self.demand_act["database"],
        }

        if filename is None:
            assert (
                identifier in self.demand_act
            ), f"Identifier '{identifier}' not found in demand activity."
            filename = f"mc_stats_{str(self.demand_act[identifier]).replace(' ','_')}_monte_carlo.json"

        write_json(filename, info_dict | statistics, folder_path=folder_path)

    def get_results_dataframe(self, method=None):
        """
        Return Monte Carlo results as a Pandas DataFrame.
        Useful for integration with Activity Browser.

        Rows correspond to Monte Carlo iterations.
        Columns correspond to LCIA methods (impact categories).

        Returns
        -------
        pandas.DataFrame
            DataFrame of shape (iterations, n_methods)
        """

        results = self.mc_results

        idx = self.lcia_methods.index(method)
        key = self.key_list[idx]

        return pd.DataFrame({key: results[key]})

        data = {key: results[key] for key in self.key_list}

        return pd.DataFrame(data)

    def get_exchange_list(self, foreground_only=False):
        """
        Get a list of all technosphere exchanges present in the LCA.

        Returns
        -------
            exchange_list : list
                List of technosphere exchanges present in the LCA.
        """

        # if the exchange list has already been generated with the same foreground_only setting, return it
        if (
            hasattr(self, "exchange_list")
            and getattr(self, "exchange_list_foreground_only", None) == foreground_only
        ):
            return self.exchange_list
        
        # Get all activities in the technosphere matrix
        self.load_lci_data()

        all_activities = [
            bd.get_activity(node_id) for node_id in self.dicts.activity.keys()
        ]

        # Collect all technosphere exchanges for all activities
        # exchange_list = []
        # for act in all_activities:
        #     exchange_list.extend(list(act.technosphere()))

        exchange_list = [
            exc
            for act in all_activities
            for exc in act.technosphere()
            if not (foreground_only and self._is_background_database(act.key[0]))
        ]

        # cache the exchange list and the setting it was built with for future use
        self.exchange_list = exchange_list
        self.exchange_list_foreground_only = foreground_only

        return exchange_list
    
    def set_default_uncertainty(self, default_type, foreground_only=False):
        """
        Add default uncertainty to exchanges missing uncertainty information.
        Exchanges with an amount of 0 are left without uncertainty.

        Parameters
        ----------
            default_type : str
                Type of default uncertainty to add. 
                Options are 'uniform' (±10%) or 'lognormal' (lognormal corresponding to Pedigree (5,5,5,5,5)). 
            foreground_only : bool, optional
                Whether to consider only foreground exchanges. Default is False.
        """
        
        print('Getting exchange list...')
        start_time = time.time()
        exchange_list = self.get_exchange_list(foreground_only=foreground_only)
        print(f'Got exchange list in {time.time() - start_time:.2f} seconds.')
        
        print(f'Total number of technosphere exchanges: {len(exchange_list)}. Setting default uncertainty where missing...')
        start_time = time.time()
        num_zero_amount = 0
        for exc in exchange_list:
            data = exc._data

            # Check if uncertainty type is missing or set to 0 (undefined) or 1 (no uncertainty)
            if data.get('uncertainty type', 0) in (0, 1):
                amt = data.get('amount', 0)

                # exchanges with an amount of 0 get no uncertainty: a range around 0 has no meaningful width and
                # the lognormal distribution is not defined for 0
                if amt == 0:
                    num_zero_amount += 1
                    continue

                if default_type == 'uniform':
                    
                    exc._data['uncertainty type'] = 4 # corresponds to uniform distribution in stats_arrays
                    
                    # Calculate bounds as ±10% of the absolute amount
                    lower_bound = 0.9 * abs(amt)
                    upper_bound = 1.1 * abs(amt)
                    
                    if amt > 0:
                        exc._data['minimum'] = lower_bound
                        exc._data['maximum'] = upper_bound
                    elif amt < 0:
                        # for negative amounts, invert the bounds
                        exc._data['minimum'] = -upper_bound
                        exc._data['maximum'] = -lower_bound
                    else:
                        raise ValueError("Amount is not a valid number.")
                    
                elif default_type == 'lognormal':
                    exc._data['uncertainty type'] = 2 # corresponds to lognormal in stats_arrays
                    
                    exc._data['loc'] = np.log(abs(amt))
                    exc._data['scale'] = 0.5952127450215152  # corresponds to Pedigree (5,5,5,5,5)
                
                else:
                    raise ValueError(f"Invalid default_type. Choose either 'uniform' or 'lognormal'. You provided: {default_type}")
                
                # Save the updated exchange data
                exc.save()
        if num_zero_amount:
            print(f'Skipped {num_zero_amount} exchanges with an amount of 0 (left without uncertainty).')
            
        # rebuild the processed arrays of the changed databases, so that this and other LCA objects use the new data
        # ('exc.save()' only updates the SQLite database in the backend whereas the LCA object uses the processed arrays as "copies" of the data in the frontend;
        # otherwise the arrays are only rebuilt when a new LCA object is created)
        bd.databases.clean()
        # Brightway25 LCA objects keep the datapackages in memory, so they have to be reloaded from disk as well
        self._reload_packages()

        print(f'Set default uncertainty in {time.time() - start_time:.2f} seconds.')
    
    def delete_all_uncertainty_data(self):
        """Delete all uncertainty information from all exchanges."""
        
        # Get user confirmation with input validation
        response = input("This will delete all uncertainty information from all exchanges. Are you sure you want to proceed? (y/N): ").strip().lower()
        
        if response not in ('y', 'yes'):
            print("Operation cancelled.")
            return
        
        print('Deleting all uncertainty information from all exchanges...')
        
        exchange_list = self.get_exchange_list()
        for exc in exchange_list:
            data = exc._data
            
            for key in ['uncertainty type', 'minimum', 'maximum', 'loc', 'scale', 'shape', 'pedigree']:
                if key in data:
                    del data[key]
            exc.save()

        # rebuild the processed arrays of the changed databases, so that this and other LCA objects use the new data
        # ('exc.save()' only updates the SQLite database in the backend whereas the LCA object uses the processed arrays as "copies" of the data in the frontend;
        # otherwise the arrays are only rebuilt when a new LCA object is created)
        bd.databases.clean()
        # Brightway25 LCA objects keep the datapackages in memory, so they have to be reloaded from disk as well
        self._reload_packages()

    def exchange_list_to_excel(self, filename=None, identifier='name', folder_path=None, foreground_only=False):
        """
        Save technosphere exchanges to an Excel file.

        Parameters
        ----------
            filename : str, optional
                Name of the Excel file to save the exchanges.
            identifier : str, optional
                Identifier to use for the filename. Default is 'name', i.e. the name of the demand activity.
            folder_path : str, optional
                Path to the folder where the Excel file will be saved. Default is None.
        """

        # get the complete list of technosphere exchanges
        exchange_list = self.get_exchange_list(foreground_only=foreground_only)
        print(f"Total number of technosphere exchanges: {len(exchange_list)}")

        # convert exchange list to a DataFrame
        start_time = time.time()
        df = pd.DataFrame([exchange_to_dict(exc) for exc in exchange_list])
        print(
            f"Converted exchange list to DataFrame in {time.time() - start_time:.2f} seconds."
        )

        if folder_path is None:
            folder_path = os.path.join(os.getcwd(), "results")

        # create the folder if it does not exist
        os.makedirs(folder_path, exist_ok=True)

        if filename is None:
            assert (
                identifier in self.demand_act
            ), f"Identifier '{identifier}' not found in demand activity."
            filename = f"technosphere_exchanges_{str(self.demand_act[identifier]).replace(' ','_')}.xlsx"

        print("folder_path", folder_path, "filename", filename)
        start_time = time.time()
        df.to_excel(
            os.path.join(folder_path, filename), index=False, engine="xlsxwriter"
        )
        print(
            f"Exported {len(df)} exchanges to {filename} in {time.time() - start_time:.2f} seconds."
        )

    def _is_background_database(self, database):
        """
        Whether a database counts as background. If 'background_databases' was given at initialisation,
        only those databases count as background. Otherwise, every database with 'ecoinvent' in its name does.
        """

        # getattr so that objects created without __init__ (e.g. older pickles) fall back to the default
        background_databases = getattr(self, "background_databases", None)
        if background_databases is None:
            return "ecoinvent" in database.lower()
        return database in background_databases

    def _background_description(self):
        """Human-readable description of which databases count as background."""

        background_databases = getattr(self, "background_databases", None)
        if background_databases is None:
            return "all databases with 'ecoinvent' in their name (default)"
        return ", ".join(sorted(background_databases))

    def _foreground_mask(self, params):
        """
        Boolean mask that is True for every parameter whose consuming activity (column)
        belongs to a foreground database, i.e. any database that is not a background database.
        Uses the same foreground definition as 'get_exchange_list()'.
        """

        # lookup table: column index -> True if the activity is in a foreground database
        is_foreground_col = np.zeros(len(self.dicts.activity), dtype=bool)
        activity_databases = self._activity_databases()
        for node_id, col in self.dicts.activity.items():
            is_foreground_col[col] = not self._is_background_database(activity_databases[node_id])

        return is_foreground_col[params["col"]]

    def print_uncertainty_info(self):
        """
        Print summary statistics about uncertainty information in the technosphere exchanges of this LCA,
        for all exchanges and separately for foreground and background exchanges.
        Uses the underlying Brightway tech_params data structure for efficient access.

        Which databases count as background is set with 'background_databases' at initialisation.
        """
        
        # make sure that the tech_params are loaded and(!) up to date
        self.load_lci_data()
        
        # Uncertainty type mapping based on stats_arrays documentation
        uncertainty_dictionary = {
            0: "Undefined",
            1: "No uncertainty",
            2: "Lognormal",
            3: "Normal",
            4: "Uniform",
            5: "Triangular",
            6: "Bernoulli",
            7: "Discrete Uniform",
            8: "Weibull",
            9: "Gamma",
            10: "Beta",
            11: "Generalized Extreme Value",
            12: "Student's T",
        }

        type_dictionary = {
            -1: "unknown",
            0: "production",
            1: "technosphere",
            2: "biosphere",
            3: "substitution",
        }

        # find all technosphere exchanges in the tech_params list
        is_technosphere = np.array(
            [
                type_dictionary.get(param_type, "other") == "technosphere"
                for param_type in self.tech_params["type"]
            ],
            dtype=bool,
        )
        technosphere_exchanges = self.tech_params[is_technosphere]

        # split into foreground and background exchanges
        is_foreground = self._foreground_mask(technosphere_exchanges)

        def print_summary(title, exchanges):
            # Get total number of exchanges
            total = len(exchanges)

            # Count uncertainty types
            type_counts = {}
            for param in exchanges:
                uncertainty_type = int(param["uncertainty_type"])
                type_counts[uncertainty_type] = type_counts.get(uncertainty_type, 0) + 1

            # Count parameters with uncertainty
            with_uncertainty = sum(
                count
                for uncertainty_type, count in type_counts.items()
                if uncertainty_type not in [0, 1]
            )

            # Print summary statistics
            print(f"\n{title}")
            print(f"  Number of exchanges: {total}")
            if total > 0:
                print(
                    f"  Exchanges with uncertainty: {with_uncertainty} ({with_uncertainty/total*100:.2f}%)"
                )
                print("  Uncertainty type distribution:")
                for uncertainty_type, count in sorted(type_counts.items()):
                    label = uncertainty_dictionary.get(uncertainty_type, "Unknown")
                    print(
                        f"    Type {uncertainty_type} ({label}): {count} ({count/total*100:.1f}%)"
                    )
            else:
                print("  No exchanges found.")

        # Execute the summary printing for all, foreground, and background exchanges
        print(f"Background databases: {self._background_description()}")
        print_summary("All technosphere exchanges", technosphere_exchanges)
        print_summary("Foreground exchanges", technosphere_exchanges[is_foreground])
        print_summary("Background exchanges", technosphere_exchanges[~is_foreground])

    def plot_parameter_distributions(
        self, iterations=1000, folder_path=None, include_biosphere=True, bins=50
    ):
        """
        Sample every foreground parameter that has uncertainty information and save one image per parameter,
        showing a histogram of the samples together with the intended (theoretical) distribution,
        the deterministic amount and the bounds. The title of each image names the exchange, the database it lives in
        (i.e. the database of its output activity), the exchange type and the distribution.

        The samples are drawn with the same random number generator as the Monte Carlo simulation. Which databases count as background is set with 'background_databases' at initialisation.
        Invalid input data cannot be sampled and raises an error; use 'validate_input_parameters()' to find it.

        Parameters
        ----------
            iterations : int, optional
                Number of samples to draw per parameter. Default is 1000.
            folder_path : str, optional
                Path to the folder where the images are saved, in one subfolder per database.
                Default is None, which results in 'results/parameter_distributions' in the current working directory.
            include_biosphere : bool, optional
                Whether to also plot the biosphere parameters of the foreground activities. Default is True.
            bins : int, optional
                Number of bins of the histograms. Default is 50.
        """

        # imported here so that importing the package stays fast (both are installed with brightway2)
        from matplotlib.figure import Figure
        from scipy import stats

        assert iterations >= 2, "'iterations' must be at least 2."

        # make sure that the parameters are loaded and up to date
        self.load_lci_data()

        if folder_path is None:
            folder_path = os.path.join(os.getcwd(), "results", "parameter_distributions")
        os.makedirs(folder_path, exist_ok=True)

        distribution_names = {d.id: d.description for d in uncertainty_choices}
        exchange_types = {0: "production", 1: "technosphere", 2: "biosphere", 3: "substitution"}

        # reverse lookups: matrix index -> activity, product or biosphere flow id
        reverse_activity_dict = {v: k for k, v in self.dicts.activity.items()}
        reverse_product_dict = {v: k for k, v in self.dicts.product.items()}
        reverse_biosphere_dict = {v: k for k, v in self.dicts.biosphere.items()}
        activity_databases = self._activity_databases()

        names = {}

        def get_name(key):
            # cached, because the same activities and flows appear in many exchanges
            if key not in names:
                try:
                    names[key] = bd.get_activity(key)["name"]
                except Exception:
                    names[key] = str(key)
            return names[key]

        def theoretical_pdf(param, xs):
            # probability density of the intended distribution (before bounds are applied), None if not available
            uncertainty_type = int(param["uncertainty_type"])
            minimum, maximum = param["minimum"], param["maximum"]
            if uncertainty_type == 2:  # lognormal; negative amounts are sampled as -lognormal
                sign = -1 if param["negative"] else 1
                return stats.lognorm.pdf(sign * xs, s=param["scale"], scale=np.exp(param["loc"]))
            if uncertainty_type == 3:  # normal
                return stats.norm.pdf(xs, loc=param["loc"], scale=param["scale"])
            if np.isnan(minimum) or np.isnan(maximum) or maximum <= minimum:
                return None
            if uncertainty_type == 4:  # uniform
                return stats.uniform.pdf(xs, loc=minimum, scale=maximum - minimum)
            if uncertainty_type == 5:  # triangular, the mode is stored in 'loc'
                mode = param["loc"] if not np.isnan(param["loc"]) else param["amount"]
                c = (mode - minimum) / (maximum - minimum)
                return stats.triang.pdf(xs, c, loc=minimum, scale=maximum - minimum)
            return None

        matrices = [("technosphere", self.tech_params, reverse_product_dict)]
        if include_biosphere:
            matrices.append(("biosphere", self.bio_params, reverse_biosphere_dict))

        n_images = 0
        for matrix_name, params, reverse_input_dict in matrices:

            # only foreground parameters with uncertainty information (types 0 and 1 have none)
            has_uncertainty = ~np.isin(params["uncertainty_type"], [0, 1])
            selected = params[self._foreground_mask(params) & has_uncertainty].copy()
            if len(selected) == 0:
                continue

            # sample with the same random number generator as the Monte Carlo simulation
            # (invalid input data raises an error here; use 'validate_input_parameters()' to find it)
            rng = MocaMCRandomNumberGenerator(selected.copy(), seed=self.seed, maximum_iterations=max(iterations, 50))
            all_samples = rng.generate(iterations)

            for i, (param, samples) in enumerate(
                tqdm.tqdm(
                    zip(selected, all_samples),
                    total=len(selected),
                    desc=f"Plotting {matrix_name} parameters",
                )
            ):
                input_key = reverse_input_dict.get(int(param["row"]))
                output_key = reverse_activity_dict.get(int(param["col"]))
                input_name, output_name = get_name(input_key), get_name(output_key)
                amount = float(param["amount"])
                distribution = distribution_names.get(int(param["uncertainty_type"]), "Unknown")

                # plot histogram, theoretical distribution, amount and bounds
                fig = Figure(figsize=(10, 5))
                ax = fig.subplots()
                ax.hist(samples, bins=bins, density=True, alpha=0.6, edgecolor="black", label=f"{iterations} samples")

                # x range covers samples, amount and input bounds, so that cut-off parts of the distribution are visible
                finite_bounds = [b for b in (param["minimum"], param["maximum"]) if np.isfinite(b)]
                xs = np.linspace(
                    min([samples.min(), amount] + finite_bounds),
                    max([samples.max(), amount] + finite_bounds),
                    500,
                )
                pdf = theoretical_pdf(param, xs)
                if pdf is not None and np.all(np.isfinite(pdf)):
                    ax.plot(xs, pdf, "r-", lw=2, label=f"Intended distribution ({distribution})")

                ax.axvline(amount, color="b", linestyle="-", label=f"Amount: {amount:.3g}")
                if not np.isnan(param["minimum"]):
                    ax.axvline(param["minimum"], color="k", linestyle="--", label=f"Minimum: {param['minimum']:.3g}")
                if not np.isnan(param["maximum"]):
                    ax.axvline(param["maximum"], color="k", linestyle=":", label=f"Maximum: {param['maximum']:.3g}")

                # the exchange lives in the database of its output (consuming) activity
                database = activity_databases.get(output_key, "unknown")
                exchange_type = exchange_types.get(int(param["type"]), "unknown")
                ax.set_title(
                    f"{input_name[:70]} → {output_name[:70]}\n"
                    f"Database: {database}  |  {exchange_type} exchange, {distribution}",
                    fontsize=10,
                )
                ax.set_xlabel("Value")
                ax.set_ylabel("Probability density")
                ax.grid(True, alpha=0.3)
                ax.legend(fontsize=8)
                fig.tight_layout()

                filename = f"{matrix_name}_{i:04d}_{re.sub(r'[^0-9A-Za-z]+', '_', input_name).strip('_')[:60]}.png"
                # one subfolder per database (characters that are not allowed in folder names are replaced)
                database_folder = os.path.join(folder_path, re.sub(r'[<>:"/\\|?*]+', "_", database).strip(" ."))
                os.makedirs(database_folder, exist_ok=True)
                fig.savefig(os.path.join(database_folder, filename), dpi=120)
                n_images += 1

        if n_images == 0:
            print("No foreground parameters with uncertainty information found, nothing to plot.")
        else:
            print(f"Saved {n_images} images to {folder_path} (one subfolder per database)")

    def print_stats(self, impcats=None):
        statistics = calculate_statistics(
            self._mc_results, lcia_methods=self.lcia_methods, key_list=self.key_list
        )

        # if impact categories are specified, filter the statistics to include only those categories
        if impcats is not None:
            statistics = {
                key: stats for key, stats in statistics.items() if key in impcats
            }

        print(f"Monte Carlo results for demand: {self.demand_act['name']}")
        for key, stats in statistics.items():
            print(f"\nImpact category: {key}")
            print(f"  Mean: {stats['mean']}")
            print(f"  Std: {stats['std']}")
            print(f"  Min: {stats['min']}")
            print(f"  Max: {stats['max']}")
            print("  Percentiles:")
            for p, value in stats["percentiles"].items():
                print(f"    {p}th percentile: {value}")


def exchange_to_dict(exc):
    """
    Convert a technosphere exchange to a dictionary.

    Parameters
    ----------
        exc : Exchange
            Technosphere exchange to convert.
    Returns
    -------
        exc_dict : dict
            Dictionary representation of the exchange.

    """

    # get the keys for the input and output activities of the exchange
    input_key = getattr(exc.input, "key")
    output_key = getattr(exc.output, "key")

    data = exc._data

    exc_dict = {
        "Input": bd.Database(input_key[0]).get(input_key[1])["name"],
        "Input Database": input_key[0],
        "Input Code": input_key[1],
        "Output": bd.Database(output_key[0]).get(output_key[1])["name"],
        "Output Database": output_key[0],
        "Output Code": output_key[1],
        "Amount": data.get("amount"),
        "Unit": data.get("unit", None),
        "Uncertainty Type": data.get("uncertainty type", None),
        "Pedigree": data.get("pedigree", None),
        "loc": data.get("loc", None),
        "scale": data.get("scale", None),
        "shape": data.get("shape", None),
        "minimum": data.get("minimum", None),
        "maximum": data.get("maximum", None),
        "Formula": data.get("formula", None),
    }

    return exc_dict


def get_lcia_methods(lcia_method_name, get_keys=False):
    """
    Get LCIA methods and their keys based on the provided method name.

    Parameters
    ----------
        lcia_method_name : str
            Name of the LCIA method, i.e. the first element of the method tuples (e.g., 'EF v3.1 no LT').
            Only methods whose name matches exactly are used.

    Returns
    -------
        lcia_methods : list
            List of LCIA methods.
        key_list : list
            List of keys for the LCIA methods.
    """

    # exact match of the method name: a substring match would also select other methods, e.g. 'EF v3.1' would select
    # 'EF v3.1 no LT', 'EF v3.1 EN15804' and (in newer ecoinvent releases) 'EN15804+A2 - Core impact categories and
    # indicators', whose impact categories contain 'EF v3.1'
    lcia_methods = [method for method in bd.methods if method[0] == lcia_method_name]

    if not lcia_methods:
        similar = sorted({method[0] for method in bd.methods if lcia_method_name.lower() in str(method).lower()})
        raise ValueError(
            f"No LCIA methods named '{lcia_method_name}' found in project '{bd.projects.current}'. "
            f"Methods with a similar name: {similar}"
        )

    key_list = get_key_list(lcia_methods)

    return lcia_methods, key_list


def get_key_list(lcia_methods):
    """
    Get a list of keys for the provided LCIA methods.

    Parameters
    ----------
        lcia_methods : list
            List of LCIA methods.

    Returns
    -------
        key_list : list
            List of keys for the LCIA methods.
    """

    # here, the impact categories are renamed to a more readable format
    key_list = []
    for method in lcia_methods:
        impact_cat = str(method[1])
        try:
            impact_unit = str(bd.methods[method]["unit"])
        except:
            raise KeyError(f"LCIA method {method} or its unit is not found in Brightway project '{bd.projects.current}'.")
        key_list.append(impact_cat + " [" + impact_unit + "]")

    # the keys must be unique, otherwise the results of different methods end up in the same list:
    # methods of different LCIA methods with the same impact category get the method name as prefix
    duplicates = {key for key in key_list if key_list.count(key) > 1}
    key_list = [
        f"{method[0]}: {key}" if key in duplicates else key
        for method, key in zip(lcia_methods, key_list)
    ]

    duplicates = sorted({key for key in key_list if key_list.count(key) > 1})
    if duplicates:
        raise ValueError(f"The LCIA methods cannot be told apart by name and unit: {duplicates}. Please pass each method only once.")

    return key_list


def calculate_statistics(
    mc_results, lcia_method_name=None, lcia_methods=None, key_list=None
):
    """
    Calculate statistics for Monte Carlo results.

    Parameters
    ----------
        mc_results : dict
            Dictionary containing the Monte Carlo results.
        lcia_methods : list
            List of LCIA methods.
        key_list : list
            List of keys for the LCIA methods.

    Returns
    -------
        mc_statistics : dict
            Dictionary containing the calculated statistics.
    """

    if lcia_methods is None:
        assert (
            lcia_method_name is not None
        ), "Either 'lcia_method_name' or 'lcia_methods' must be provided."
        lcia_methods, key_list = get_lcia_methods(lcia_method_name)
    else:
        assert (
            key_list is not None
        ), "key_list must be provided if lcia_method_name is not provided."

    # calculate statistics
    mc_statistics = {}
    for i in range(len(lcia_methods)):
        percentiles = {
            "5": np.percentile(mc_results[key_list[i]], 5),
            "10": np.percentile(mc_results[key_list[i]], 10),
            "25": np.percentile(mc_results[key_list[i]], 25),
            "50": np.percentile(mc_results[key_list[i]], 50),
            "75": np.percentile(mc_results[key_list[i]], 75),
            "90": np.percentile(mc_results[key_list[i]], 90),
            "95": np.percentile(mc_results[key_list[i]], 95),
        }
        mc_statistics[key_list[i]] = {
            "mean": np.mean(mc_results[key_list[i]]),
            "std": np.std(mc_results[key_list[i]]),
            "min": float(np.min(mc_results[key_list[i]])),
            "max": float(np.max(mc_results[key_list[i]])),
            "percentiles": percentiles,
        }

    return mc_statistics


def write_json(filename, dict_to_write, folder_path=None):
    """
    Write a dictionary to a JSON file.

    Parameters
    ----------
    filename : str
        Name of the JSON file to write.
    dict_to_write : dict
        Dictionary to write to the JSON file.
    folder_path : str, optional
        Path to the folder where the JSON file will be saved. If None, a default "results" folder is used.

    """

    if folder_path is None:
        folder_path = os.path.join(os.getcwd(), "results")

    # create the folder if it does not exist
    os.makedirs(folder_path, exist_ok=True)

    with open(os.path.join(folder_path, filename), "w") as file:
        json.dump(dict_to_write, file, indent=4)

    print(f"Successfully wrote to {os.path.join(folder_path, filename)}")
