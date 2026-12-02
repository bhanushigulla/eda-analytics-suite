# Exploratory Data Analysis (EDA) Suite

Automated data cleaning, outlier profiling, statistical summaries, and Matplotlib/Seaborn visual storytelling — available both as reproducible **Jupyter Notebooks** and an interactive **Web Dashboard** on **Port `5003`**.

## Features
- Missing-value audit & median/mode imputation
- Duplicate removal & category whitespace/case normalization
- IQR outlier detection & winsorization
- Automated Pearson correlation heatmap, distribution KDEs, and category boxplots
- Custom CSV upload & cleaned CSV export

## Run
```bash
python app.py
# Open http://127.0.0.1:5003
```
