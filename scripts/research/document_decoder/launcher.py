"""Pinned local controller. Fixed image and limits, no host data mounts."""
import json
import re
import time
import uuid

from . import journal
from . import receipt as receipt_contract
from . import validation as v
from .stream import TransportError, exchange

DOCKER = "/opt/homebrew/bin/docker"
TAG = "arvectum/document-decoder:lab-20261206-r7-compat"
IMAGE = "sha256:ebbc620e9627da9334613923bc8b172fce0d89491cbcca4914a5bea63bd04ea6"
ENTRY = ["/usr/local/bin/python","-I","-B","/opt/arvectum-decoder/worker/worker.py"]
VERSIONS = {"poppler":"26.07.0-4+arvectum1","antiword":"0.37-18+arvectum1","xlrd":"2.0.2",
            "ooxml":"ta-ref-3b61031da95ff696338de6cfda4aefe4f9337786deaaaaf9f73c888c3dd46381"}
TMPFS = "rw,nosuid,nodev,noexec,size=32m,mode=1777"
LIMITS = {"memory":268435456,"memory_swap":268435456,"nano_cpus":500000000,
          "pids":32,"tmpfs_bytes":33554432,"shm_bytes":8388608,
          "wall_seconds":35,"response_bytes":v.MAX_WIRE,"stderr_bytes":8192}
LABEL = "arvectum.decoder.lab.run"


class LaunchError(RuntimeError):
    def __init__(self, reason, receipt):
        super().__init__(reason)
        self.receipt = receipt


def control(args, deadline):
    return exchange([DOCKER,*args], b"", deadline, out_cap=262144, err_cap=8192)


def require(args, deadline):
    rc,out,_ = control(args,deadline)
    if rc:
        raise TransportError("docker_control_failure")
    return out


def inspect(target, deadline, missing=False):
    rc,out,err = control(["inspect","--type","container",target],deadline)
    if rc:
        if missing and (b"No such container" in err or b"No such object" in err):
            return None
        raise TransportError("inspect_failure")
    result = json.loads(out)
    if type(result) is not list or len(result)!=1:
        raise TransportError("inspect_identity")
    return result[0]


def owned(obj,name,token,cid=None):
    ident=obj.get("Id","")
    if (not re.fullmatch("[a-f0-9]{64}",ident)
            or (cid is not None and ident!=cid)
            or obj.get("Name")!="/"+name
            or obj.get("Config",{}).get("Labels",{}).get(LABEL)!=token):
        raise TransportError("ownership_mismatch")
    return ident


def verify_config(obj):
    h=obj["HostConfig"];c=obj["Config"]
    # Docker Desktop reports null after exit, but explicit false is
    # required before dispatch and in every non-exited state.
    oom_setting=h.get("OomKillDisable")
    oom_ok=(oom_setting is False or (oom_setting is None
            and obj.get("State",{}).get("Status")=="exited"
            and obj.get("State",{}).get("Running") is False))
    if (obj.get("Image")!=IMAGE or c.get("Entrypoint")!=ENTRY or c.get("Cmd") not in (None,[])
            or c.get("User")!="10001:10001" or c.get("Tty") is not False
            or c.get("OpenStdin") is not True
            or obj.get("Mounts")!=[] or h.get("Binds") or h.get("VolumesFrom")
            or h.get("Privileged") is not False or h.get("NetworkMode")!="none"
            or h.get("ReadonlyRootfs") is not True or h.get("CapDrop")!=["ALL"]
            or h.get("CapAdd") or h.get("SecurityOpt")!=["no-new-privileges"]
            or h.get("Memory")!=LIMITS["memory"] or h.get("MemorySwap")!=LIMITS["memory_swap"]
            or h.get("NanoCpus")!=LIMITS["nano_cpus"] or h.get("PidsLimit")!=LIMITS["pids"]
            or h.get("Tmpfs")!={"/tmp":TMPFS} or h.get("ShmSize")!=LIMITS["shm_bytes"]
            or h.get("PidMode")!="" or h.get("IpcMode")!="private"
            or not oom_ok or h.get("AutoRemove") is not False
            or h.get("RestartPolicy",{}).get("Name")!="no"
            or h.get("LogConfig",{}).get("Type")!="none"
            or h.get("PortBindings") or h.get("PublishAllPorts")
            or h.get("Devices") or h.get("DeviceRequests")):
        raise TransportError("envelope_mismatch")


def check_exit(state,rc,err,failure):
    # The daemon state, not an arbitrary CLI exit code, is the OOM evidence.
    if type(state.get("OOMKilled")) is not bool or type(state.get("Running")) is not bool:
        raise TransportError("invalid_exit_state")
    if state["OOMKilled"]:
        raise TransportError("resource_limit")
    if failure:
        raise TransportError(failure)
    if (state["Running"] or state.get("Status")!="exited"
            or type(state.get("ExitCode")) is not int or state["ExitCode"]!=0
            or type(rc) is not int or rc!=0 or err):
        raise TransportError("worker_failure")


def launch(metadata,original):
    from . import admission
    return admission.launch(metadata,original)


def _launch(metadata,original,seconds,out_cap,*,token=None):
    # Private test controls can only narrow the envelope.
    if not 0<seconds<=35 or not 0<out_cap<=v.MAX_WIRE:
        raise ValueError("test envelope")
    request=v.validate_request(metadata,original)
    header=json.dumps(request,separators=(",",":")).encode()+b"\n"
    token=uuid.uuid4().hex if token is None else token
    name="arvectum-decoder-lab-"+token
    with journal.locked(token,IMAGE,create=True) as run:
        return _run(request,metadata,original,header,token,name,seconds,out_cap,run)


def _run(request,metadata,original,header,token,name,seconds,out_cap,run):
    started=time.monotonic(); deadline=started+seconds
    receipt={"schema":"arvectum_decoder_host_receipt_v1","run_id":token,
             "container_id":None,"image":IMAGE,"image_verified":False,"source_sha256":request["source_sha256"],
             "request_metadata_sha256":v.sha(metadata),"result_sha256":None,
             "metadata_sha256":v.sha(header[:-1]),"response_sha256":None,
             "limits":dict(LIMITS,wall_seconds=seconds,response_bytes=out_cap),
             "exit_code":None,"oom_killed":None,"cleanup":"not_created","elapsed_ms":None}
    cid=None; create_attempted=False; outcome=None; failure=None
    try:
        actual=require(["image","inspect",TAG,"--format","{{.Id}}"],deadline).decode().strip()
        if actual!=IMAGE:
            raise TransportError("image_mismatch")
        run.save("creating")
        create_attempted=True
        raw=require(["create","--name",name,"--label",LABEL+"="+token,"--pull","never",
            "-i","--network","none","--read-only","--user","10001:10001",
            "--memory","256m","--memory-swap","256m","--cpus",".5","--pids-limit","32",
            "--cap-drop","ALL","--security-opt","no-new-privileges","--ipc","private",
            "--shm-size","8m","--log-driver","none","--tmpfs","/tmp:"+TMPFS,TAG],deadline)
        candidate=raw.decode().strip()
        if not re.fullmatch("[a-f0-9]{64}",candidate):
            raise TransportError("create_identity")
        obj=inspect(candidate,deadline)
        cid=owned(obj,name,token,candidate)
        run.save("created",cid)
        receipt["container_id"]=cid;receipt["cleanup"]="pending"
        verify_config(obj)
        if obj.get("State",{}).get("Status")!="created" or obj.get("State",{}).get("Running") is not False:
            raise TransportError("unexpected_initial_state")
        receipt["image_verified"]=True
        run.save("starting",cid)
        rc=None;out=b"";err=b""
        try:
            rc,out,err=exchange([DOCKER,"start","-a","-i",cid],header+original,deadline,
                                out_cap=out_cap,err_cap=LIMITS["stderr_bytes"])
        except TransportError as exc:
            failure=str(exc)
        final=inspect(cid,time.monotonic()+3)
        owned(final,name,token,cid)
        verify_config(final)
        state=final["State"]
        receipt["exit_code"]=state["ExitCode"];receipt["oom_killed"]=state["OOMKilled"]
        check_exit(state,rc,err,failure)
        if time.monotonic() >= deadline:
            raise TransportError("deadline")
        outcome=v.validate_result(header[:-1],original,out,VERSIONS)
        if time.monotonic() >= deadline:
            raise TransportError("deadline")
        receipt["response_sha256"]=v.sha(out)
        receipt["result_sha256"]=v.sha(receipt_contract.canonical(outcome))
    except (TransportError,v.ContractError) as exc:
        failure=str(exc)
    except Exception:  # noqa: BLE001 — fail closed; unknown controller/cleanup state
        failure="controller_failure"
    finally:
        if create_attempted:
            try:
                cleanup_deadline=time.monotonic()+6
                obj=inspect(cid or name,cleanup_deadline,missing=True)
                if obj is not None:
                    exact=owned(obj,name,token,cid)
                    receipt["container_id"]=exact
                    require(["rm","-f",exact],cleanup_deadline)
                    if inspect(exact,cleanup_deadline,missing=True) is not None:
                        raise TransportError("cleanup_unconfirmed")
                    run.save("removed",exact)
                    receipt["cleanup"]="removed"
                else:
                    # Unknown create result may appear later: fail closed,
                    # leave unique token in receipt for reconciliation.
                    receipt["cleanup"]="absent" if cid else "create_uncertain"
                    if cid is None:
                        failure="create_uncertain"
                        run.save("uncertain")
                    else:
                        run.save("removed",cid)
            except Exception:  # noqa: BLE001 — fail closed; unknown controller/cleanup state
                receipt["cleanup"]="unconfirmed"
                failure="cleanup_unconfirmed"
        else:
            # No create command was issued in this execution.
            run.save("not_created")
        receipt["elapsed_ms"]=int((time.monotonic()-started)*1000)
    if failure:
        raise LaunchError(failure,receipt)
    if outcome is None or receipt["cleanup"]!="removed":
        raise LaunchError("incomplete_run",receipt)
    try:
        receipt_contract.check(receipt,metadata,header[:-1],original,outcome,IMAGE,
                               dict(LIMITS,wall_seconds=seconds,response_bytes=out_cap))
    except ValueError:
        raise LaunchError("receipt_invalid",receipt) from None
    return outcome,receipt

def recover(token):
    """Explicit recovery only; do not search or remove unrelated containers.

    A missing container after an unacknowledged create is uncertain, not
    terminal. A later invocation can reconcile a late-arriving create.
    """
    with journal.locked(token,IMAGE) as run:
        state=run.state
        if state["phase"] in {"removed","not_created"}:
            return dict(state)
        if state["phase"]=="prepared":
            run.save("not_created")
            return dict(run.state)
        deadline=time.monotonic()+6
        name="arvectum-decoder-lab-"+token
        cid=state["cid"]
        obj=inspect(cid or name,deadline,missing=True)
        if obj is None:
            if cid is not None:
                # Also check the reserved name. Never accept a name reuse
                # as proof that a different object belongs to this run.
                other=inspect(name,deadline,missing=True)
                if other is not None:
                    owned(other,name,token,cid)
                    raise TransportError("inconsistent_container_lookup")
                run.save("removed",cid)
            else:
                run.save("uncertain")
            return dict(run.state)
        exact=owned(obj,name,token,cid)
        if obj.get("Image")!=IMAGE:
            raise TransportError("image_mismatch")
        run.save("created",exact)
        require(["rm","-f",exact],deadline)
        if inspect(exact,deadline,missing=True) is not None:
            raise TransportError("cleanup_unconfirmed")
        run.save("removed",exact)
        return dict(run.state)
