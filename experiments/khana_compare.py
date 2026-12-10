"""Compare frozen text and reference scorers using stratified validation-only calibration."""
import csv
import json
import time
from collections import Counter
from pathlib import Path
import numpy as np
from khana_features import picture, records
from khana_recognition import (bank, probabilities, references, evidence, rerank, ranking, decision,
                               BASE, OUT, baseline, food_id, encode)


def write_csv(path, rows):
    with path.open("w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def choose(keys, train, trials):
    return max(keys,key=lambda k:sum(trials[k][i]["top1_correct"] for i in train))


def thresholds(rows):
    # Highest accepted accuracy at >=80% coverage; prefer greater coverage on ties.
    best=(-1,-1)
    chosen=[0,-1]
    for s in [0,.1,.25,.5,.75]:
        for m in [-1,0,.025,.05,.1,.2]:
            kept=[r for r in rows if decision(r["score"],r["margin"],(s,m))=="identified"]
            if len(kept)<.8*len(rows):
                continue
            metric=(sum(r["top1_correct"] for r in kept)/len(kept),len(kept))
            if metric>best:
                best,chosen=metric,[s,m]
    return chosen


def main():
    baseline.offline()
    inputs,labels,_,_=baseline.read_inputs()
    observed=baseline.read_checkpoint(BASE/"predictions.csv",inputs,labels)
    catalog,old,new,model,proc=bank()
    assert catalog==labels
    indices,proto,images=references(labels)
    reference_rows=records("reference")
    deltas=[]
    for group,index in enumerate(indices):
        row=next(r for r in reference_rows if r["catalog_key"]==labels[index])
        serial=encode([picture(row,"reference")],model,proc)[0]
        np.testing.assert_allclose(serial,images[group,0],rtol=1e-4,atol=1e-5)
        deltas.append(float(np.max(np.abs(serial-images[group,0]))))
    baseline.write_json(OUT/"reference_batch_check.json",dict(samples=len(deltas),max_absolute_difference=max(deltas)))
    assert json.loads((baseline.DATASET/"summary.json").read_text())["deduplication"]["cross_split_matches"]==0
    specs={"A":[("all",False,"text",0)],"B":[],"C":[],"D":[],"E":[("whole",False,"text",0)]}
    for crop in ["all","whole"]:
        specs["B"].append((crop,True,"text",0))
        for method in ["prototype","neighbor"]:
            specs["C"].append((crop,False,method,1))
            for weight in [.25,.5,.75]:
                specs["D"].append((crop,True,method,weight))
    keys=sum(specs.values(),[])
    trials={k:[] for k in keys}
    restricted={"prototype":[], "neighbor":[]}
    errors=[]
    folds=[]
    seen=Counter()
    for row in inputs:
        key=row["sha256"]
        label=row["catalog_key"]
        folds.append(seen[label]%5)
        seen[label]+=1
        filename=Path(label)/(key+".npz")
        with np.load(OUT/"validation"/filename) as f:
            full,full_time=f["features"],float(f["seconds"])
        single=OUT/"single"/filename
        if not single.exists():
            image=picture(row,"validation")
            start=time.perf_counter()
            vec=encode([image],model,proc)
            elapsed=time.perf_counter()-start
            single.parent.mkdir(parents=True,exist_ok=True)
            with single.with_suffix(".tmp").open("wb") as f:
                np.savez(f,features=vec,seconds=elapsed)
            single.with_suffix(".tmp").replace(single)
        with np.load(single) as f:
            whole,whole_time=f["features"],float(f["seconds"])
        features={"whole":(whole,whole_time),"all":(full,full_time)}
        for method, similarities in evidence(whole[0],proto,images).items():
            ranking_indices=indices[np.argsort(-similarities)]
            restricted[method].append(dict(image_sha256=key,ground_truth=label,
                prediction=labels[ranking_indices[0]],raw_top3=json.dumps([labels[i] for i in ranking_indices[:3]])))
        for crop,enhanced,method,weight in keys:
            vec,elapsed=features[crop]
            start=time.perf_counter()
            matrix=probabilities(vec,new if enhanced else old,model)
            if weight:
                vis=evidence(vec[0],proto,images)[method]
                matrix=rerank(matrix,indices,vis,weight)
            first,raw,app,score,margin=ranking(matrix)
            latency=elapsed+time.perf_counter()-start
            app_names=[labels[i] for i in app]
            raw_names=[labels[i] for i in raw]
            if (crop,enhanced,method,weight)==specs["A"][0]:
                saved=observed[key]
                assert np.allclose(matrix.max(axis=0),json.loads(saved["raw_max_scores"]),atol=2e-5,rtol=1e-5)
                assert app_names==json.loads(saved["app_top3"]) and raw_names==json.loads(saved["raw_top3"])
                assert round(score,3)==float(saved["prediction_score"])
                if labels[first]!=label:
                    errors.append(dict(image_sha256=key,truth=label,prediction=labels[first],
                        whole_prediction=labels[int(matrix[0].argmax())],
                        winning_view=int(matrix[:,first].argmax()),truth_whole=float(matrix[0,labels.index(label)]),
                        prediction_whole=float(matrix[0,first]),prediction_max=score))
                latency=float(saved["inference_seconds"])
            trials[crop,enhanced,method,weight].append(dict(image_sha256=key,ground_truth=label,
                prediction=labels[first],app_top3=json.dumps(app_names),raw_top3=json.dumps(raw_names),
                returned_labels=len(app),top1_correct=int(labels[first]==label),app_top3_correct=int(label in app_names),
                raw_top3_correct=int(label in raw_names),score=score,margin=margin,inference_seconds=latency))
    ids=list(range(len(inputs)))
    write_csv(OUT/"baseline_error_views.csv",errors)
    for method,rows in restricted.items():
        write_csv(OUT/("restricted_"+method+".csv"),rows)
    summary={}
    configurations={}
    for variant,options in specs.items():
        rows=[None]*len(ids)
        for fold in range(5):
            train=[i for i in ids if folds[i]!=fold]
            k=choose(options,train,trials)
            limits=thresholds([trials[k][i] for i in train])
            for i in ids:
                if folds[i]==fold:
                    r=trials[k][i].copy()
                    r.update(fold=fold,configuration=str(k),status=decision(r["score"],r["margin"],limits) if variant!="A" else "identified")
                    rows[i]=r
        stats,matrix,columns=baseline.results(rows,labels)
        accepted=[r for r in rows if r["status"]=="identified"]
        stats.update(accepted=len(accepted),rejected=len(rows)-len(accepted),coverage=len(accepted)/len(rows),
                     accepted_accuracy=sum(r["top1_correct"] for r in accepted)/len(accepted))
        summary[variant]=stats
        write_csv(OUT/(variant+"_predictions.csv"),rows)
        write_csv(OUT/(variant+"_confusion.csv"),[dict(zip(["ground_truth",*columns],r)) for r in matrix])
        k=choose(options,ids,trials)
        crop,enhanced,method,weight=k
        configurations[variant]=dict(crop=crop,enhanced=enhanced,method=method,weight=weight,
                                      thresholds=thresholds(trials[k]))
    # Prefer the simpler text-only method on equal accuracy.
    winner=max(["A","E","B","C","D"],key=lambda v:summary[v]["top1_correct"])
    selected=configurations[winner]
    baseline.write_json(OUT/"selected.json",selected)
    final_key=tuple(selected[field] for field in ("crop","enhanced","method","weight"))
    fitted=[dict(r,status=decision(r["score"],r["margin"],selected["thresholds"])) for r in trials[final_key]]
    write_csv(OUT/"selected_fitted_predictions.csv",fitted)
    baseline.write_json(OUT/"comparison.json",dict(selected=winner,configurations=configurations,metrics=summary))
    write_csv(OUT/"ablations.csv",[dict(crop=k[0],enhanced=k[1],method=k[2],weight=k[3],
        correct=sum(r["top1_correct"] for r in rs),idli_correct=sum(r["top1_correct"] for r in rs if r["ground_truth"]=="idli"),
        idli_as_sambar=sum(r["ground_truth"]=="idli" and r["prediction"]=="sambar" for r in rs)) for k,rs in trials.items()])
    for v,s in summary.items():
        print(v,s["top1_correct"],s["macro_f1"],s["accepted"],configurations[v])
    print("Selected",winner)


if __name__=="__main__":
    main()
