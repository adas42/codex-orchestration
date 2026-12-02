# Repo rules: ChessAnalysisPipeline

- You may edit existing files within the task's scope.
- Always name the YAML file you mean. Several are usually in play: the
  pipeline YAML that CHAP runs (e.g. `pipeline_map_strain_nopar.yaml`),
  the `map_config.yaml` that `common.YAMLWriter` dumps, and input configs
  such as `tth_calibration_result.yaml`.
- chess-scanparsers: use the checkout on `PYTHONPATH`; never install it.
