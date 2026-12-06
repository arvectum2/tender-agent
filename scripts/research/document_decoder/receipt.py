"""Successful run receipt binding; no cryptographic attestation claim."""
import hashlib
import json
import re


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")


def check(receipt, metadata, header, original, result, image, limits):
    required={"schema","run_id","container_id","image","image_verified",
              "source_sha256","request_metadata_sha256","metadata_sha256",
              "response_sha256","result_sha256","limits","exit_code",
              "oom_killed","cleanup","elapsed_ms"}
    if type(receipt) is not dict or set(receipt)!=required:
        raise ValueError("receipt_shape")
    if (receipt["schema"]!="arvectum_decoder_host_receipt_v1"
            or receipt["image"]!=image or receipt["image_verified"] is not True
            or receipt["cleanup"]!="removed" or receipt["oom_killed"] is not False
            or type(receipt["exit_code"]) is not int or receipt["exit_code"]!=0
            or type(receipt["elapsed_ms"]) is not int or receipt["elapsed_ms"]<0
            or receipt["source_sha256"]!=sha(original)
            or receipt["request_metadata_sha256"]!=sha(metadata)
            or receipt["metadata_sha256"]!=sha(header)
            or receipt["result_sha256"]!=sha(canonical(result))
            or type(receipt["limits"]) is not dict or set(receipt["limits"])!=set(limits)
            or any(type(receipt["limits"][k]) is not type(limits[k])
                   or receipt["limits"][k]!=limits[k] for k in limits)):
        raise ValueError("receipt_binding")
    for key,n in (("run_id",32),("container_id",64),("response_sha256",64)):
        val=receipt[key]
        if not isinstance(val,str) or not re.fullmatch("[a-f0-9]{"+str(n)+"}",val):
            raise ValueError("receipt_identity")
    return receipt
