.. SPDX-FileCopyrightText: 2026 Maria Höller, German Aerospace Center (DLR)
..
.. SPDX-License-Identifier: BSD-3-Clause

MOCA - Uncertainty in Life Cycle Assessment
===========================================

Welcome to the documentation for MOCA, the Python package for uncertainty analysis in Life Cycle Assessment (LCA).

This package offers:

- Fast and parallelised Monte Carlo simulations for LCA
- Easy integration with existing LCA workflows
- Support for both `Brightway2 <https://docs.brightway.dev/en/legacy/index.html>`_ and `Brightway25 <https://docs.brightway.dev/en/latest/>`_ (see :ref:`installation`)
- Pre-processing to define default uncertainty distributions for LCA parameters

.. grid:: 1 2 2 2
   :gutter: 2

   .. card:: Installation
      :link: installation
      :link-type: doc
      :class-card: sd-shadow-md sd-rounded-md sd-bg-light

      How to install and set up moca_uncertainty_lca.

   .. card:: Getting Started
      :link: tutorial
      :link-type: doc
      :class-card: sd-shadow-md sd-rounded-md sd-bg-light

      Step-by-step guide for new users.

   .. card:: Code Examples
      :link: examples
      :link-type: doc
      :class-card: sd-shadow-md sd-rounded-md sd-bg-light

      Practical examples and code snippets.

   .. card:: API Reference
      :link: api_reference
      :link-type: doc
      :class-card: sd-shadow-md sd-rounded-md sd-bg-light

      Full API documentation.
   
   .. card:: FAQ
      :link: faq
      :link-type: doc
      :class-card: sd-shadow-md sd-rounded-md sd-bg-light

      Frequently asked questions.

.. admonition:: New: MOCA for Brightway25 (beta)

   MOCA 2.0 brings support for Brightway25 and is now available as a beta version. New features will be developed for this version, while MOCA 1.x remains available for Brightway2. See :ref:`installation` to get started.

.. note::
   This documentation is a work in progress. Contributions and feedback are welcome!

.. toctree::
   :maxdepth: 2
   :hidden:

   installation
   tutorial
   examples
   api_reference
   faq
