"""Educational Qlib LightGBM test; no trading based on this model."""
from pathlib import Path
import os
for key in ("LOGNAME","USER","LNAME","USERNAME"):
    os.environ[key]="anonymous"
import pandas as pd
import numpy as np
import qlib
from qlib.data.dataset import DatasetH
from qlib.data.dataset.handler import DataHandlerLP
from qlib.contrib.model.gbdt import LGBModel
from qlib.workflow import R
BASE=Path(__file__).resolve().parent
os.environ["MLFLOW_ALLOW_FILE_STORE"]="true"
local=BASE/"qlib_local_data"
local.mkdir(exist_ok=True)
qlib.init(provider_uri=str(local),exp_manager={"class":"MLflowExpManager","module_path":"qlib.workflow.expm",
    "kwargs":{"uri":(BASE/"qlib_runs").as_uri(),"default_exp_name":"QuantLab"}})
df=pd.read_csv(BASE/"510300_daily.csv",index_col=0,parse_dates=True).sort_index()
c=df.Close
x=pd.DataFrame({"ret1":c.pct_change(),"ret5":c.pct_change(5),"ret20":c.pct_change(20),
    "ma20_ratio":c/c.rolling(20).mean()-1,"ma60_ratio":c/c.rolling(60).mean()-1,
    "vol20":c.pct_change().rolling(20).std(),"range":(df.High-df.Low)/c},index=df.index)
y=(c.shift(-5)/c-1).rename("next5_return")
data=pd.concat({"feature":x,"label":y.to_frame()},axis=1).dropna()
data.index=pd.MultiIndex.from_arrays([data.index,["SH510300"]*len(data)],names=["datetime","instrument"])
# Gaps before the validation/test boundary prevent leakage of forward labels.
segments={"train":("2020-01-01","2023-12-15"),"valid":("2024-01-01","2024-12-15"),"test":("2025-01-01","2026-12-30")}
dataset=DatasetH(handler=DataHandlerLP.from_df(data),segments=segments)
model=LGBModel(num_boost_round=100,early_stopping_rounds=10,num_threads=2,seed=42,num_leaves=8,learning_rate=0.03,verbosity=-1)
with R.start(experiment_name="ETF_educational"):
    model.fit(dataset,verbose_eval=20)
    pred=model.predict(dataset)
labels=dataset.prepare("test",col_set="label").iloc[:,0]
result=pd.concat([pred.rename("prediction"),labels.rename("actual")],axis=1).dropna()
result.to_csv(BASE/"qlib_predictions.csv")
metrics={"test_observations":len(result),"pearson_corr":float(result.prediction.corr(result.actual)),
 "direction_accuracy":float((np.sign(result.prediction)==np.sign(result.actual)).mean()),
 "mean_abs_error":float((result.prediction-result.actual).abs().mean())}
pd.Series(metrics).to_csv(BASE/"qlib_metrics.csv",header=["value"])
print("Qlib version:",qlib.__version__)
print("Qlib LightGBM model trained and out-of-sample predictions saved:",metrics)
print("Educational single ETF demo; this is NOT a proven trading strategy.")


