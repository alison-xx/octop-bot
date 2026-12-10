"""Build and try the Octop Bot image for Tencent Cloud Marketplace.

    set -a; . ~/.config/octop-bot/cvm.env; set +a
    uv run --with tencentcloud-sdk-python python deploy/tencent-market/build_image.py build 1.0.9
    uv run --with tencentcloud-sdk-python python deploy/tencent-market/build_image.py try img-xxxx
    uv run --with tencentcloud-sdk-python python deploy/tencent-market/build_image.py end ins-xxxx

build: start an Ubuntu 24.04 builder, run setup.sh over TAT, stop it, save a custom image,
       copy it to the mainland regions in OCTOP_MARKET_SYNC and terminate the builder (always,
       even on failure). Prints the image id.
try:   start a pay-as-you-go instance from an image, as a buyer would, with TCP 80 open only to
       this machine's public address. Prints its URL and the first-sign-in password.
end:   terminate a `try` instance.

Reads the API key from OCTOP_CVM_SECRET_ID / OCTOP_CVM_SECRET_KEY (~/.config/octop-bot/cvm.env).
Region, zone and size: OCTOP_MARKET_REGION / OCTOP_MARKET_ZONE / OCTOP_MARKET_TYPE
(default ap-hongkong-2, SA9.MEDIUM8).
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import sys
import time
import urllib.request
from pathlib import Path

from tencentcloud.common.credential import Credential
from tencentcloud.cvm.v20170312 import cvm_client
from tencentcloud.cvm.v20170312 import models as cm
from tencentcloud.tat.v20201028 import models as tm
from tencentcloud.tat.v20201028 import tat_client
from tencentcloud.vpc.v20170312 import models as vm
from tencentcloud.vpc.v20170312 import vpc_client

BASE_IMAGE = os.environ.get("OCTOP_MARKET_BASE_IMAGE", "img-mmytdhbn")  # Ubuntu Server 24.04 LTS
# Built in Hong Kong: ghcr.io image downloads stall on mainland servers. The image is then
# copied to the mainland regions buyers use.
REGION = os.environ.get("OCTOP_MARKET_REGION", "ap-hongkong")
ZONE = os.environ.get("OCTOP_MARKET_ZONE", "ap-hongkong-2")
# 2 vCPU 8 GB builder; buyers are told 2 vCPU 4 GB is enough.
INSTANCE_TYPE = os.environ.get("OCTOP_MARKET_TYPE", "SA9.MEDIUM8")
SYNC_REGIONS = [
    r for r in os.environ.get("OCTOP_MARKET_SYNC", "ap-guangzhou,ap-shanghai").split(",") if r
]
BUILD_GROUP = "octop-bot-market-build"  # no inbound rules: the builder is driven over TAT
TEST_GROUP = "octop-bot-market-try"


def log(message: str) -> None:
    print(time.strftime("%H:%M:%S"), message, flush=True)


class Cloud:
    def __init__(self) -> None:
        cred = Credential(os.environ["OCTOP_CVM_SECRET_ID"], os.environ["OCTOP_CVM_SECRET_KEY"])
        self.cvm = cvm_client.CvmClient(cred, REGION)
        self.tat = tat_client.TatClient(cred, REGION)
        self.vpc = vpc_client.VpcClient(cred, REGION)

    def run(self, image: str, name: str, groups: list[str]) -> str:
        run = cm.RunInstancesRequest()
        run.InstanceChargeType = "POSTPAID_BY_HOUR"
        run.InstanceType = INSTANCE_TYPE
        run.ImageId = image
        run.Placement = cm.Placement()
        run.Placement.Zone = ZONE
        run.SystemDisk = cm.SystemDisk()
        run.SystemDisk.DiskType, run.SystemDisk.DiskSize = "CLOUD_BSSD", 40
        # No VPC given: the zone's default VPC and subnet, as most buyers use.
        run.SecurityGroupIds = groups
        run.InternetAccessible = cm.InternetAccessible()
        run.InternetAccessible.InternetChargeType = "TRAFFIC_POSTPAID_BY_HOUR"
        run.InternetAccessible.InternetMaxBandwidthOut = 100
        run.InternetAccessible.PublicIpAssigned = True
        run.LoginSettings = cm.LoginSettings()
        # Commands go over TAT and no SSH is open; the password only satisfies the API.
        run.LoginSettings.Password = "Oc" + secrets.token_urlsafe(18) + "9!"
        run.InstanceName = name
        tag = cm.Tag()
        tag.Key, tag.Value = "octop", name
        spec = cm.TagSpecification()
        spec.ResourceType, spec.Tags = "instance", [tag]
        run.TagSpecification = [spec]
        instance = self.cvm.RunInstances(run).InstanceIdSet[0]
        log(f"{instance} starting in {ZONE} from {image}")
        self.wait_state(instance, "RUNNING")
        return instance

    def terminate(self, instance: str) -> None:
        req = cm.TerminateInstancesRequest()
        req.InstanceIds = [instance]
        self.cvm.TerminateInstances(req)
        log(f"{instance} terminating")

    def wait_state(self, instance: str, want: str) -> None:
        for _ in range(120):
            req = cm.DescribeInstancesStatusRequest()
            req.InstanceIds = [instance]
            found = self.cvm.DescribeInstancesStatus(req).InstanceStatusSet
            state = found[0].InstanceState if found else "?"
            if state == want:
                log(f"{instance} {state}")
                return
            if state == "LAUNCH_FAILED":
                raise RuntimeError(f"{instance} failed to launch")
            time.sleep(5)
        raise TimeoutError(f"{instance} never reached {want}")

    def wait_agent(self, instance: str) -> None:
        for _ in range(60):
            req = tm.DescribeAutomationAgentStatusRequest()
            req.InstanceIds = [instance]
            found = self.tat.DescribeAutomationAgentStatus(req).AutomationAgentSet
            if found and found[0].AgentStatus == "Online":
                return
            time.sleep(5)
        raise TimeoutError("automation agent never came online")

    def shell(self, instance: str, script: str, timeout: int = 600) -> tuple[bool, str]:
        command = tm.RunCommandRequest()
        command.Content = base64.b64encode(script.encode()).decode()
        command.InstanceIds = [instance]
        command.CommandType = "SHELL"
        command.Timeout = timeout
        command.Username = "root"
        command.WorkingDirectory = "/root"
        invocation = self.tat.RunCommand(command).InvocationId
        deadline = time.monotonic() + timeout + 120
        while time.monotonic() < deadline:
            req = tm.DescribeInvocationTasksRequest()
            f = tm.Filter()
            f.Name, f.Values = "invocation-id", [invocation]
            req.Filters, req.HideOutput = [f], False
            tasks = self.tat.DescribeInvocationTasks(req).InvocationTaskSet
            if tasks and tasks[0].TaskStatus not in ("PENDING", "DELIVERING", "RUNNING", "START"):
                result = tasks[0].TaskResult
                output = (
                    base64.b64decode(result.Output or "").decode(errors="replace") if result else ""
                )
                code = result.ExitCode if result else None
                return tasks[0].TaskStatus == "SUCCESS" and code == 0, output
            time.sleep(10)
        raise TimeoutError("command did not finish in time")

    def public_ip(self, instance: str) -> str:
        req = cm.DescribeInstancesRequest()
        req.InstanceIds = [instance]
        return self.cvm.DescribeInstances(req).InstanceSet[0].PublicIpAddresses[0]

    def group(self, name: str) -> str:
        req = vm.DescribeSecurityGroupsRequest()
        f = vm.Filter()
        f.Name, f.Values = "security-group-name", [name]
        req.Filters = [f]
        found = self.vpc.DescribeSecurityGroups(req).SecurityGroupSet
        if found:
            group = str(found[0].SecurityGroupId)
        else:
            create = vm.CreateSecurityGroupRequest()
            create.GroupName, create.GroupDescription = name, "Octop Bot market image " + name
            group = str(self.vpc.CreateSecurityGroup(create).SecurityGroup.SecurityGroupId)
        # A group made through the API has no rules, which also blocks all outbound traffic.
        policies = vm.DescribeSecurityGroupPoliciesRequest()
        policies.SecurityGroupId = group
        egress = self.vpc.DescribeSecurityGroupPolicies(policies).SecurityGroupPolicySet.Egress
        if not any(p.CidrBlock == "0.0.0.0/0" and p.Action == "ACCEPT" for p in egress or []):
            rule = vm.SecurityGroupPolicy()
            rule.Protocol, rule.Port, rule.CidrBlock, rule.Action = (
                "ALL",
                "ALL",
                "0.0.0.0/0",
                "ACCEPT",
            )
            rule.PolicyDescription = "outbound for packages and images"
            add = vm.CreateSecurityGroupPoliciesRequest()
            add.SecurityGroupId = group
            add.SecurityGroupPolicySet = vm.SecurityGroupPolicySet()
            add.SecurityGroupPolicySet.Egress = [rule]
            self.vpc.CreateSecurityGroupPolicies(add)
        return group

    def try_group(self, cidr: str) -> str:
        group = self.group(TEST_GROUP)
        policies = vm.DescribeSecurityGroupPoliciesRequest()
        policies.SecurityGroupId = group
        ingress = self.vpc.DescribeSecurityGroupPolicies(policies).SecurityGroupPolicySet.Ingress
        if not any(p.CidrBlock == cidr and p.Port == "80" for p in ingress or []):
            rule = vm.SecurityGroupPolicy()
            rule.Protocol, rule.Port, rule.CidrBlock, rule.Action = "TCP", "80", cidr, "ACCEPT"
            rule.PolicyDescription = "Octop Bot web, tester only"
            add = vm.CreateSecurityGroupPoliciesRequest()
            add.SecurityGroupId = group
            add.SecurityGroupPolicySet = vm.SecurityGroupPolicySet()
            add.SecurityGroupPolicySet.Ingress = [rule]
            self.vpc.CreateSecurityGroupPolicies(add)
        return group


def build(version: str) -> int:
    cloud = Cloud()
    builder = cloud.run(BASE_IMAGE, "octop-bot-market-builder", [cloud.group(BUILD_GROUP)])
    try:
        cloud.wait_agent(builder)
        digest = _amd64_digest(version)
        log(f"running setup.sh for {version} ({digest}, 10-20 minutes)")
        setup = base64.b64encode((Path(__file__).parent / "setup.sh").read_bytes()).decode()
        # TAT returns only the start of a long output: keep the log on the builder, return its
        # tail, then remove both so the image carries neither.
        ok, output = cloud.shell(
            builder,
            f"echo {setup} | base64 -d > /root/setup.sh; "
            f"OCTOP_BOT_VERSION={version} OCTOP_BOT_IMAGE_DIGEST={digest} "
            "bash /root/setup.sh > /root/setup.log 2>&1; rc=$?; "
            "tail -60 /root/setup.log; rm -f /root/setup.sh /root/setup.log; "
            "history -c; exit $rc",
            timeout=3600,
        )
        print(output[-6000:])
        if not ok:
            log("setup.sh failed")
            return 1
        stop = cm.StopInstancesRequest()
        stop.InstanceIds, stop.StopType = [builder], "SOFT_FIRST"
        cloud.cvm.StopInstances(stop)
        cloud.wait_state(builder, "STOPPED")
        create = cm.CreateImageRequest()
        create.InstanceId = builder
        create.ImageName = f"octop-bot-{version}-ubuntu24-" + time.strftime("%Y%m%d%H%M")
        create.ImageDescription = f"Octop Bot {version} on Ubuntu Server 24.04 LTS (Docker)"
        image = cloud.cvm.CreateImage(create).ImageId
        log(f"image {image} creating")
        for _ in range(240):
            req = cm.DescribeImagesRequest()
            req.ImageIds = [image]
            found = cloud.cvm.DescribeImages(req).ImageSet
            state = found[0].ImageState if found else "?"
            if state == "NORMAL":
                log(f"image {image} ready")
                if SYNC_REGIONS:
                    sync = cm.SyncImagesRequest()
                    sync.ImageIds, sync.DestinationRegions = [image], SYNC_REGIONS
                    cloud.cvm.SyncImages(sync)
                    log(
                        f"copying to {', '.join(SYNC_REGIONS)} (same name, new ids; about 10 minutes)"
                    )
                print(image)
                return 0
            if state in ("CREATEFAILED", "IMPORTFAILED"):
                raise RuntimeError(f"image {image} {state}")
            time.sleep(10)
        raise TimeoutError(f"image {image} never became ready")
    finally:
        try:
            cloud.terminate(builder)
        except Exception as exc:  # noqa: BLE001 - report and leave it for a manual check
            log(f"could not terminate {builder}: {exc}")


def _amd64_digest(version: str) -> str:
    """The linux/amd64 manifest digest of nas-<version>, read from ghcr.io on this machine.

    The builder checks the image it got (from dl.lynxce.cn or ghcr.io) against it.
    """
    repo = "alison-xx/octop-bot"
    with urllib.request.urlopen(
        f"https://ghcr.io/token?scope=repository:{repo}:pull", timeout=20
    ) as r:
        token = json.load(r)["token"]
    req = urllib.request.Request(
        f"https://ghcr.io/v2/{repo}/manifests/nas-{version}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.oci.image.index.v1+json,"
            "application/vnd.docker.distribution.manifest.list.v2+json",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        index = json.load(r)
    for entry in index["manifests"]:
        if entry.get("platform") == {"architecture": "amd64", "os": "linux"}:
            return str(entry["digest"])
    raise RuntimeError(f"nas-{version} has no linux/amd64 image")


def try_image(image: str) -> int:
    cloud = Cloud()
    me = urllib.request.urlopen("https://api.ipify.org", timeout=10).read().decode().strip()
    group = cloud.try_group(f"{me}/32")
    instance = cloud.run(image, "octop-bot-market-try", [group])
    cloud.wait_agent(instance)
    ok, output = cloud.shell(
        instance,
        "for i in $(seq 60); do octop-bot info | grep -q 运行中 && break; sleep 5; done; octop-bot info",
    )
    print(output)
    log(f"{instance} http://{cloud.public_ip(instance)} (end it with: end {instance})")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "build":
        return build(argv[1])
    if len(argv) == 2 and argv[0] == "try":
        return try_image(argv[1])
    if len(argv) == 2 and argv[0] == "end":
        Cloud().terminate(argv[1])
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
