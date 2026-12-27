# Assumed NVIDIA GB10 responses (not hardware captures)

Hand-authored CSV examples for the exact queries in `gpu_external_guest`. NVIDIA's
[known issues](https://docs.nvidia.com/dgx/dgx-spark/known-issues.html#nvidia-smi-reports-memory-usage-not-supported)
document iGPU memory being unsupported; the
[hardware guide](https://docs.nvidia.com/dgx/dgx-spark/hardware.html) documents one
128 GB coherent system pool. Field strings, the other missing fields and numeric
samples are assumptions, not specifications or observations from a DGX Spark.
