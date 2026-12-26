
"""
Docker management interface.

This module deliberately does not execute uploaded scripts.
It provides safe inventory and monitoring interfaces for
containers created by a separately secured hosting service.
"""

import logging
import docker
from docker.errors import DockerException, NotFound

logger = logging.getLogger(__name__)


class DockerManager:

    def __init__(self):
        try:
            self.client = docker.from_env()
            self.client.ping()
        except DockerException as exc:
            logger.exception("Docker connection failed")
            raise RuntimeError(
                "Docker service is unavailable"
            ) from exc

    def get_status(self, container_id):

        try:
            container = self.client.containers.get(
                container_id
            )

            container.reload()

            return {
                "id": container.short_id,
                "status": container.status,
                "name": container.name,
            }

        except NotFound:
            return {
                "status": "not_found"
            }

        except DockerException:
            logger.exception("Container status error")
            return {
                "status": "error"
            }

    def stop(self, container_id):

        try:
            container = self.client.containers.get(
                container_id
            )

            if container.status == "running":
                container.stop(timeout=5)

            return True

        except NotFound:
            return False

        except DockerException:
            logger.exception("Container stop failed")
            return False

    def remove(self, container_id):

        try:
            container = self.client.containers.get(
                container_id
            )

            container.remove(force=False)
            return True

        except NotFound:
            return False

        except DockerException:
            logger.exception("Container removal failed")
            return False

    def get_logs(self, container_id, tail=30):

        try:
            container = self.client.containers.get(
                container_id
            )

            return container.logs(
                tail=min(max(tail, 1), 30),
                timestamps=True
            ).decode("utf-8", errors="replace")

        except (NotFound, DockerException):
            logger.exception("Container log retrieval failed")
            return "Logs unavailable."
