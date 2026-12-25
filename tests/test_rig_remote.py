import hashlib
import io
import os
import subprocess
import sys
import tarfile
import time

import pytest

from flotilla.rig import remote
from rigssh import machine, tagged

linux = pytest.mark.skipif(sys.platform != "linux", reason="the machine's scripts use GNU tools and /proc")
# A run is found by its tag among all the processes of the machine, so two suites at once must not share one.
T1, T2 = f"j1-{os.urandom(4).hex()}", f"j10-{os.urandom(4).hex()}"


def ssh(tmp_path, script, *args, stdin=None, timeout=20):
    argv = remote.ssh_argv("h:1", tmp_path / "k", tmp_path / "kh", remote.line(script, *args), stdin=stdin is not None)
    if stdin is None:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    return subprocess.run(argv, input=stdin, capture_output=True, timeout=timeout)


def run_line(box, tag, *argv, status=None, pairs=()):
    return (remote.RUN, box / "work/P/runs" / tag, status or box / "st", tag, box / "work/cache", "600",
            str(len(pairs)), *pairs, *argv)


def tar_bytes(files):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return out.getvalue()


def digest(data):
    return hashlib.sha256(data).hexdigest(), str(len(data))


@pytest.mark.parametrize("bad", ["-oProxyCommand=x:22", "host:0", "host:99999", "ho st:22", ":22", "host", "",
                                 "h;id:22"])
def test_an_address_that_is_not_one_is_refused(bad):
    with pytest.raises(ValueError):
        remote.address(bad)


def test_ssh_reads_no_config_and_forwards_nothing(tmp_path):
    argv = remote.ssh_argv("ssh4.vast.ai:30001", tmp_path / "k", tmp_path / "m1", "true")
    assert argv[argv.index("-F") + 1] == "/dev/null" and "-a" in argv and "ClearAllForwardings=yes" in argv
    assert "BatchMode=yes" in argv and f"UserKnownHostsFile={tmp_path / 'm1'}" in argv and "-n" in argv
    assert argv[-2:] == ["root@ssh4.vast.ai", "true"] and argv[argv.index("-p") + 1] == "30001"
    assert "-n" not in remote.ssh_argv("ssh4.vast.ai:30001", tmp_path / "k", tmp_path / "m1", "true", stdin=True)


@linux
def test_a_hostile_argv_arrives_as_written(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    (box / "work/P/runs" / T1).mkdir(parents=True)
    argv = ["printf", "%s|", "a b", "$HOME", "$(id)", "x;y", "-n", "'q'", '"d"', "\\", "{a,b}", "X=1"]
    out = ssh(tmp_path, *run_line(box, T1, *argv))
    assert out.stdout.decode() == "".join(f"{a}|" for a in argv[2:])


@linux
def test_only_the_named_env_reaches_the_command(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    (box / "work/P/runs" / T1).mkdir(parents=True)
    monkeypatch.setenv("FLOTILLA_LEAK", "secret")
    out = ssh(tmp_path, *run_line(box, T1, "sh", "-c", 'echo "$SCENE ${FLOTILLA_LEAK:-none} $FLOTILLA_RUN"',
                                  pairs=("SCENE=night",)))
    assert out.stdout.decode().strip() == f"night none {T1}"


@linux
def test_the_status_file_carries_the_code_and_the_measurements(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    (box / "work/P/runs" / T1).mkdir(parents=True)
    out = ssh(tmp_path, *run_line(box, T1, "sh", "-c", "exit 7"))
    status = ssh(tmp_path, remote.STATUS, box / "st").stdout.decode()
    assert out.returncode == 7 and status.startswith("exit=7 ") and "peak_kb=" in status and "cpu_s=" in status


@linux
def test_a_command_past_the_remote_limit_reads_timeout(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    (box / "work/P/runs" / T1).mkdir(parents=True)
    line = list(run_line(box, T1, "sleep", "30"))
    line[5] = "1"
    ssh(tmp_path, *line)
    assert ssh(tmp_path, remote.STATUS, box / "st").stdout.decode().startswith("exit=timeout ")


@linux
def test_receive_checks_the_stream_before_it_marks_complete(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    rev = box / "work/P/rev/abc"
    data = tar_bytes({"a.txt": "1"})
    assert ssh(tmp_path, remote.CHECK, rev).stdout.decode().startswith("absent")
    cut = ssh(tmp_path, remote.RECEIVE, rev, *digest(data), stdin=data[:512])
    assert cut.returncode == 65 and ssh(tmp_path, remote.CHECK, rev).stdout.decode().startswith("absent")
    assert ssh(tmp_path, remote.RECEIVE, rev, *digest(data), stdin=data).returncode == 0
    assert ssh(tmp_path, remote.CHECK, rev).stdout.decode().startswith("present")
    run = box / "work/P/runs" / T1
    assert ssh(tmp_path, remote.STAGE, rev, run).returncode == 0 and (run / "a.txt").read_text() == "1"
    assert not (run / ".flotilla-complete").exists()


@linux
def test_a_second_receive_of_one_revision_does_not_nest(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    rev = box / "work/P/rev/abc"
    data = tar_bytes({"a.txt": "1"})
    ssh(tmp_path, remote.RECEIVE, rev, *digest(data), stdin=data)
    ssh(tmp_path, remote.RECEIVE, rev, *digest(data), stdin=data)
    assert sorted(p.name for p in rev.iterdir()) == [".flotilla-complete", "a.txt"]


def start(tmp_path, box, tag, *argv, status):
    line = remote.line(*run_line(box, tag, *argv, status=status))
    return subprocess.Popen(remote.ssh_argv("h:1", tmp_path / "k", tmp_path / "kh", line), stdin=subprocess.DEVNULL)


def wait_tagged(box, tag, count):
    end = time.time() + 10
    while len(tagged(box, tag, wait=0)) < count and time.time() < end:
        time.sleep(0.05)


@linux
def test_stop_ends_the_group_and_the_tagged(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    (box / "work/P/runs" / T1).mkdir(parents=True)
    child = start(tmp_path, box, T1, "sh", "-c", "setsid sleep 60 & sleep 60", status=box / "st")
    wait_tagged(box, T1, 3)
    assert ssh(tmp_path, remote.STOP, box / "st", T1).returncode == 0
    child.wait(15)
    assert tagged(box, T1) == []
    assert ssh(tmp_path, remote.STATUS, box / "st").stdout.decode().startswith("exit=stopped ")


@linux
def test_stop_of_one_run_leaves_its_neighbour(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    for tag in (T1, T2):
        (box / "work/P/runs" / tag).mkdir(parents=True)
    a = start(tmp_path, box, T1, "sleep", "60", status=box / "st1")
    b = start(tmp_path, box, T2, "sleep", "60", status=box / "st2")
    wait_tagged(box, T1, 1)
    wait_tagged(box, T2, 1)
    ssh(tmp_path, remote.STOP, box / "st1", T1)
    a.wait(15)
    assert tagged(box, T1) == [] and tagged(box, T2, wait=0) != []
    ssh(tmp_path, remote.STOP, box / "st2", T2)
    b.wait(15)


@linux
def test_a_stop_before_the_run_wrote_its_group_still_finds_it_by_its_tag(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    (box / "work/P/runs" / T1).mkdir(parents=True)
    child = start(tmp_path, box, T1, "sleep", "60", status=box / "st")
    end, stopped = time.time() + 5, 0
    while time.time() < end and child.poll() is None:
        said = ssh(tmp_path, remote.STOP, box / "st", T1).stdout.decode()
        stopped += int(said.split()[-1])
    child.wait(15)
    assert stopped > 0 and child.returncode != 0 and tagged(box, T1) == []


def test_readings_report_memory_cpus_and_disk(tmp_path, monkeypatch):
    if sys.platform != "linux":
        pytest.skip("reads /proc")
    box = machine(tmp_path, monkeypatch)
    line = ssh(tmp_path, remote.READINGS, box / "work").stdout.decode()
    fields = dict(item.split("=") for item in line.split())
    assert int(fields["mem_kb"]) > 0 and int(fields["cpus"]) > 0 and int(fields["disk_free_mb"]) >= 0
    assert fields["gpu_free_mb"] == "-1"          # no nvidia-smi on the test machine


@linux
def test_prune_keeps_what_is_recent_or_running(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    project = box / "work/P"
    for sha in ("old", "new"):
        (project / "rev" / sha).mkdir(parents=True)
    old = time.time() - 3 * 86400
    os.utime(project / "rev" / "old", (old, old))
    (project / "runs" / "stale").mkdir(parents=True)
    os.utime(project / "runs" / "stale", (old, old))
    out = ssh(tmp_path, remote.PRUNE, project, "0", box / "work/cache", "0")
    assert out.returncode == 0 and out.stdout.decode().startswith("free_mb=")
    assert sorted(p.name for p in (project / "rev").iterdir()) == ["new"]
    assert not (project / "runs" / "stale").exists()


@linux
def test_receive_refuses_a_whole_stream_whose_digest_is_not_the_one_sent(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    rev = box / "work/P/rev/abc"
    data = tar_bytes({"a.txt": "1"})
    other = hashlib.sha256(b"something else").hexdigest()
    assert ssh(tmp_path, remote.RECEIVE, rev, other, str(len(data)), stdin=data).returncode == 65
    assert ssh(tmp_path, remote.CHECK, rev).stdout.decode().startswith("absent")


@linux
def test_prune_keeps_the_cache_while_a_command_may_use_it(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    project, cache = box / "work/P", box / "work/cache"
    (cache / "uv").mkdir(parents=True)
    (project / "runs" / T1).mkdir(parents=True)
    child = start(tmp_path, box, T1, "sleep", "30", status=project / "runs" / f"{T1}.run")
    wait_tagged(box, T1, 1)
    out = ssh(tmp_path, remote.PRUNE, project, "5", cache, "999999999")
    assert out.returncode == 0 and (cache / "uv").exists()
    ssh(tmp_path, remote.STOP, project / "runs" / f"{T1}.run", T1)
    child.wait(15)


@linux
def test_a_command_killed_well_inside_its_limit_is_not_a_timeout(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    (box / "work/P/runs" / T1).mkdir(parents=True)
    out = ssh(tmp_path, *run_line(box, T1, "sh", "-c", "kill -9 $$"))
    status = ssh(tmp_path, remote.STATUS, box / "st").stdout.decode()
    assert out.returncode == 137 and status.startswith("exit=137 ")


@linux
def test_cpu_of_a_helper_that_left_the_group_is_counted(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    (box / "work/P/runs" / T1).mkdir(parents=True)
    # the helper outlives the command, as a browser does until the run's stop: nobody waits for it
    ssh(tmp_path, *run_line(box, T1, "sh", "-c",
                            'setsid sh -c "while :; do :; done" > /dev/null 2>&1 & sleep 6'), timeout=40)
    fields = dict(item.split("=") for item in ssh(tmp_path, remote.STATUS, box / "st").stdout.decode().split())
    ssh(tmp_path, remote.STOP, box / "st", T1)
    assert int(fields["cpu_s"]) >= 3


@linux
def test_a_run_of_another_machine_on_the_same_host_is_not_a_neighbour(tmp_path, monkeypatch):
    """Runs of one machine share its cache; a tagged process with another cache - another box on this host, as two
    test suites side by side - is no run on this machine, and must not mark the measure shared."""
    box = machine(tmp_path, monkeypatch)
    for tag in (T1, T2):
        (box / "work/P/runs" / tag).mkdir(parents=True)
    line = list(run_line(box, T2, "sleep", "8", status=box / "st2"))
    line[4] = tmp_path / "elsewhere" / "cache"
    other = subprocess.Popen(remote.ssh_argv("h:1", tmp_path / "k", tmp_path / "kh", remote.line(*line)),
                             stdin=subprocess.DEVNULL)
    wait_tagged(box, T2, 1)
    ssh(tmp_path, *run_line(box, T1, "sleep", "3"), timeout=40)
    other.wait(30)
    assert "shared=0" in ssh(tmp_path, remote.STATUS, box / "st").stdout.decode()


@linux
def test_a_run_sharing_the_machine_marks_its_measure_shared(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    for tag in (T1, T2):
        (box / "work/P/runs" / tag).mkdir(parents=True)
    other = start(tmp_path, box, T2, "sleep", "8", status=box / "st2")
    wait_tagged(box, T2, 1)
    ssh(tmp_path, *run_line(box, T1, "sleep", "5"), timeout=40)
    alone = ssh(tmp_path, remote.STATUS, box / "st").stdout.decode()
    other.wait(30)
    ssh(tmp_path, *run_line(box, T1, "sleep", "3", status=box / "st3"), timeout=40)
    assert "shared=1" in alone and "shared=0" in ssh(tmp_path, remote.STATUS, box / "st3").stdout.decode()


def _samplers(status):
    found = []
    for proc in os.listdir("/proc"):
        if proc.isdigit():
            try:
                argv = open(f"/proc/{proc}/cmdline", "rb").read().split(b"\0")
            except OSError:
                continue
            if b"sampler" in argv and str(status).encode() + b".peak" in argv:
                found.append(int(proc))
    return found


@linux
def test_the_sampler_ends_with_its_run_however_the_run_ends(tmp_path, monkeypatch):
    import signal
    box = machine(tmp_path, monkeypatch)
    (box / "work/P/runs" / T1).mkdir(parents=True)
    child = start(tmp_path, box, T1, "sleep", "60", status=box / "st")
    end = time.time() + 10
    while not _samplers(box / "st") and time.time() < end:
        time.sleep(0.1)
    leader = int((box / "st.running").read_text().split()[0].split("=")[1])
    os.kill(leader, signal.SIGKILL)            # RUN dies other than through STOP
    end = time.time() + 8
    while _samplers(box / "st") and time.time() < end:
        time.sleep(0.2)
    left = _samplers(box / "st")
    ssh(tmp_path, remote.STOP, box / "st", T1)
    child.wait(15)
    assert left == []


@linux
def test_a_command_that_leaves_a_process_holding_the_output_still_ends(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    (box / "work/P/runs" / T1).mkdir(parents=True)
    began = time.time()
    out = ssh(tmp_path, *run_line(box, T1, "sh", "-c", "sleep 30 & echo done"), timeout=60)
    assert out.returncode == 0 and time.time() - began < 15 and tagged(box, T1) == []


@linux
def test_cpu_of_a_helper_whose_name_holds_spaces_is_counted(tmp_path, monkeypatch):
    box = machine(tmp_path, monkeypatch)
    (box / "work/P/runs" / T1).mkdir(parents=True)
    helper = "printf 'Isolated Web Co' > /proc/self/comm; while :; do :; done"
    ssh(tmp_path, *run_line(box, T1, "sh", "-c", f'setsid sh -c "{helper}" > /dev/null 2>&1 & sleep 6'), timeout=40)
    fields = dict(item.split("=") for item in ssh(tmp_path, remote.STATUS, box / "st").stdout.decode().split())
    ssh(tmp_path, remote.STOP, box / "st", T1)
    assert int(fields["cpu_s"]) >= 3


# 0.11.0: the machine's size is its container's, for packing

def fake_root(tmp_path, *, meminfo_total=256 * 1024 * 1024, available=200 * 1024 * 1024, v2=True,
              limit=8 * 1024 ** 3, current=6 * 1024 ** 3, inactive=3 * 1024 ** 3, quota="400000 100000"):
    root = tmp_path / "root"
    (root / "proc").mkdir(parents=True)
    (root / "proc/meminfo").write_text(f"MemTotal: {meminfo_total} kB\nMemAvailable: {available} kB\n")
    cg = root / "sys/fs/cgroup"
    if v2:
        cg.mkdir(parents=True)
        (cg / "memory.max").write_text(f"{limit}\n")
        (cg / "memory.current").write_text(f"{current}\n")
        (cg / "memory.stat").write_text(f"anon 1\ninactive_file {inactive}\n")
        (cg / "cpu.max").write_text(f"{quota}\n")
    else:
        (cg / "memory").mkdir(parents=True)
        (cg / "cpu").mkdir(parents=True)
        (cg / "memory/memory.limit_in_bytes").write_text(f"{limit}\n")
        (cg / "memory/memory.usage_in_bytes").write_text(f"{current}\n")
        (cg / "memory/memory.stat").write_text(f"cache 5\ntotal_inactive_file {inactive}\n")
        q, p = quota.split()
        (cg / "cpu/cpu.cfs_quota_us").write_text(f"{q}\n")
        (cg / "cpu/cpu.cfs_period_us").write_text(f"{p}\n")
    return root


def readings(tmp_path, monkeypatch, root):
    box = machine(tmp_path, monkeypatch)
    line = ssh(tmp_path, remote.READINGS, box / "work", root).stdout.decode()
    return {k: int(v) for k, v in (item.split("=") for item in line.split())}


def fake_nvidia_smi(tmp_path, monkeypatch, *, total, free):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tool = bin_dir / "nvidia-smi"
    tool.write_text(f'#!/bin/bash\ncase "$*" in *memory.total*) echo {total};; *memory.free*) echo {free};; '
                    '*) echo 0;; esac\n')
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


@linux
@pytest.mark.parametrize("v2", [True, False])
def test_readings_report_the_containers_limits(tmp_path, monkeypatch, v2):
    got = readings(tmp_path, monkeypatch, fake_root(tmp_path, v2=v2))
    assert got["mem_limit_kb"] == 8 * 1024 * 1024          # the cgroup's 8 GB, not the host's 256 GB
    assert got["cpus"] <= 4                                # the quota's 4 cores, whatever nproc says
    assert got["mem_kb"] == (8 - (6 - 3)) * 1024 * 1024    # page cache that can be reclaimed is free


@linux
def test_readings_without_a_cgroup_limit_report_the_machine(tmp_path, monkeypatch):
    got = readings(tmp_path, monkeypatch, fake_root(tmp_path, limit=2 ** 63 - 1, quota="max 100000"))
    assert got["mem_limit_kb"] == 256 * 1024 * 1024 and got["mem_kb"] == 200 * 1024 * 1024


@linux
def test_a_gpu_that_reports_no_memory_is_no_gpu(tmp_path, monkeypatch):
    fake_nvidia_smi(tmp_path, monkeypatch, total=0, free=0)
    got = readings(tmp_path, monkeypatch, fake_root(tmp_path))
    assert got["gpu_total_mb"] == -1 and got["gpu_free_mb"] == -1


@linux
def test_an_unreadable_usage_never_reports_the_whole_limit_free(tmp_path, monkeypatch):
    root = fake_root(tmp_path)
    (root / "sys/fs/cgroup/memory.current").unlink()
    got = readings(tmp_path, monkeypatch, root)
    assert got["mem_kb"] == 200 * 1024 * 1024 and got["mem_limit_kb"] == 8 * 1024 * 1024
