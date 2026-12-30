import asyncio
import re
import time
from pprint import pformat
from typing import Any

import logging
logger = logging.getLogger(__name__)

from kubernetes import client, config

class KubernetesWaitTimeout(Exception):
    """Deployments didn't reach the wanted number of replicas in time; the message says why, shard by shard"""


class KubernetesManager(object):
    def __init__(self, namespace):
        self._namespace = namespace

        try:
            # This only works within a pod - connects to the running k8s instance
            config.load_incluster_config()
        except config.config_exception.ConfigException as e:
            try:
                # If loading incluster_config failed, try to load regular config file from user's ~/.kube
                config.load_kube_config()
            except config.config_exception.ConfigException as e:
                raise Exception("Failed to load k8s config - is the environment set up?")

        self._apps = client.AppsV1Api()
        self._core = client.CoreV1Api()

    async def _set_replicas(self, deployment_map: dict[str, int], wait: bool, timeout_seconds: int) -> None:
        # deployment_map = { deployment_name (string) : replicas (int) }
        # ex: { "bungee" : 1 }

        for deployment_name in deployment_map:
            replicas = deployment_map[deployment_name]
            if replicas != 0 and replicas != 1:
                raise Exception(f"Replicas for {deployment_name} must be either 0 or 1, not {replicas}")
            try:
                self._apps.patch_namespaced_deployment(deployment_name, self._namespace, {'spec': {'replicas': replicas}})
            except client.rest.ApiException as e:
                if e.status == 404:
                    # Deployment does not exist
                    raise Exception("{} not found".format(deployment_name))
                else:
                    # Other error
                    raise e

        if wait:
            deadline = time.monotonic() + timeout_seconds
            while True:
                shards = await self.list(list(deployment_map))

                not_done = []
                for shard in deployment_map:
                    if deployment_map[shard] == 0:
                        # Stopping - check for still alive pods
                        if "pod_name" in shards[shard]:
                            not_done.append(shard)
                    else:
                        # Starting - check available replicas
                        if shards[shard]['available_replicas'] != 1:
                            not_done.append(shard)

                if not not_done:
                    break

                if time.monotonic() >= deadline:
                    raise KubernetesWaitTimeout(self._describe_timeout(deployment_map, not_done, timeout_seconds))
                await asyncio.sleep(1)

    def _describe_timeout(self, deployment_map: dict[str, int], not_done: list[str], timeout_seconds: int) -> str:
        """Says, for each deployment that didn't get there, what its pods are stuck on"""
        starting = [name for name in not_done if deployment_map[name] != 0]
        stopping = [name for name in not_done if deployment_map[name] == 0]
        lines = []
        if starting:
            lines.append(f"Timed out after {timeout_seconds}s starting [{','.join(starting)}]")
        if stopping:
            lines.append(f"Timed out after {timeout_seconds}s stopping [{','.join(stopping)}]")
        for name in not_done:
            try:
                reason = self._describe_deployment(name, deployment_map[name] != 0)
            except client.rest.ApiException as e:
                logger.exception(f"Failed to read why {name} isn't ready")
                reason = f"couldn't read its state ({e.status} {e.reason})"
            except Exception as e:
                logger.exception(f"Failed to read why {name} isn't ready")
                reason = f"couldn't read its state ({e})"
            lines.append(f"- {name}: {reason}")
        if starting:
            lines.append("Shards that didn't start are still set to run, and will start by themselves if they can; stop them to give up")
        return "\n".join(lines)

    def _describe_deployment(self, name: str, starting: bool) -> str:
        deployment = self._apps.read_namespaced_deployment(name, self._namespace)
        labels = deployment.spec.selector.match_labels or {}
        selector = ",".join(f"{key}={value}" for key, value in labels.items())
        pods = self._core.list_namespaced_pod(self._namespace, label_selector=selector).items

        if not starting:
            return "; ".join(f"{pod.metadata.name} is still {pod.status.phase}"
                             + (" (terminating)" if pod.metadata.deletion_timestamp else "")
                             for pod in pods) or "stopped just now"

        # Old pods still shutting down don't explain why the new one isn't up
        pods = [pod for pod in pods if not pod.metadata.deletion_timestamp] or pods
        if not pods:
            # The pod couldn't even be created, e.g. a quota refused it
            for condition in deployment.status.conditions or []:
                if condition.type == "ReplicaFailure" and condition.status == "True":
                    return f"no pod could be created: {condition.message}"
            return "no pod has been created yet"
        return "; ".join(self._describe_pod(pod) for pod in pods)

    @staticmethod
    def _describe_pod(pod) -> str:
        name = pod.metadata.name
        if pod.metadata.deletion_timestamp:
            return f"{name} is shutting down"

        for condition in pod.status.conditions or []:
            if condition.type == "PodScheduled" and condition.status != "True":
                message = (condition.message or condition.reason or "no reason given").strip()
                if pod.status.nominated_node_name:
                    return (f"{name} can't be scheduled yet; lower priority pods are being evicted "
                            f"from {pod.status.nominated_node_name} to make room ({message})")
                return f"{name} can't be scheduled: {message}"

        statuses = (pod.status.init_container_statuses or []) + (pod.status.container_statuses or [])
        for status in statuses:
            state = status.state
            if state.waiting and state.waiting.reason not in (None, "ContainerCreating", "PodInitializing"):
                message = f": {state.waiting.message}" if state.waiting.message else ""
                restarts = f" after {status.restart_count} restarts" if status.restart_count else ""
                return f"{name} container {status.name} is {state.waiting.reason}{restarts}{message}"
            if state.terminated and state.terminated.exit_code != 0:
                return f"{name} container {status.name} exited with code {state.terminated.exit_code} ({state.terminated.reason})"

        if pod.status.phase == "Running":
            return f"{name} is running but not ready yet"
        return f"{name} is {pod.status.phase}"

    async def _start_stop_common(self, names, replicas, wait, timeout_seconds):
        deployment_map = {}
        if type(names) is not list:
            names = [names,]
        for name in names:
            deployment_map[name.replace("_", "")] = replicas

        await self._set_replicas(deployment_map, wait, timeout_seconds)

    async def start(self, names, wait=True, timeout_seconds=240):
        await self._start_stop_common(names, 1, wait, timeout_seconds)

    async def stop(self, names, wait=True, timeout_seconds=90):
        await self._start_stop_common(names, 0, wait, timeout_seconds)

    async def restart(self, names, wait=True, timeout_seconds=240):
        await self.stop(names, wait, timeout_seconds)
        await self.start(names, wait, timeout_seconds)

    async def list(self, names: list[str] = []) -> dict[str, dict[str, Any]]:
        """Returns the namespace's deployments (only those named, if any are) with their replicas and pod

        Pods are labelled app=<deployment name>, which is how names selects them. Most deployments carry
        the same label and are selected the same way; the rest (redis, mysql) are read by name.
        """
        selector = None if not names else f"app in ({','.join(names)})"

        result = {}

        deployments = self._apps.list_namespaced_deployment(self._namespace, label_selector=selector).items
        found = {deployment.metadata.name for deployment in deployments}
        for name in names:
            if name not in found:
                deployments.append(self._apps.read_namespaced_deployment(name, self._namespace))

        for deployment in deployments:
            name = deployment.metadata.name

            data = {}
            data["replicas"] = deployment.spec.replicas
            if deployment.status.available_replicas is None:
                data["available_replicas"] = 0
            else:
                data["available_replicas"] = deployment.status.available_replicas
            result[name] = data

        pods = self._core.list_namespaced_pod(self._namespace, label_selector=selector)
        for pod in pods.items:
            # Pods stopped by a host reboot stay listed until someone deletes them
            if pod.status.phase in ("Succeeded", "Failed"):
                continue

            pod_name = pod.metadata.name
            for deployment_name in result:
                if re.fullmatch(deployment_name + '-[0-9a-z]+-[0-9a-z]+', pod_name):
                    result[deployment_name]["pod_name"] = pod_name
                    break

        logger.debug("Deployment list: {}".format(pformat(result)))

        #for deployment_name in result:
        #    if "pod_name" in result[deployment_name]:
        #        logger.info(pformat(client.CoreV1Api().read_namespaced_pod_log(pod_name, self._namespace)))

        return result

    @property
    def namespace(self):
        return self._namespace
