# Raw data (not included)

Download the public Apple Health export from Kaggle and save it here as `health_data.csv` (about 180 MB, 1,072,129 rows).

Columns used: `type`, `sourceName`, `m_startDate`, `m_startTime`, `m_endDate`, `m_endTime`, `value`.

The raw file names the device owner in `sourceName`, so it is kept out of this repository. The pipeline replaces that name with a neutral label in every output.
