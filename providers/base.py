"""Interface base padronizada para todos os providers de hardware do Setup Hub."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ProviderStatus:
    """Snapshot padronizado de estado retornado por qualquer provider."""

    provider_id: str
    name: str
    connected: bool = False
    connection_type: str = "disconnected"
    state: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "name": self.name,
            "connected": self.connected,
            "connection_type": self.connection_type,
            "state": self.state,
            "error": self.error,
        }


class BaseProvider(ABC):
    """Contrato abstrato desacoplado para controle de categorias de hardware."""

    provider_id: str = "base"
    display_name: str = "Base Provider"

    @abstractmethod
    def connect(self) -> bool:
        """Estabelece conexão com o hardware/serviço sem lançar exceções fatais."""

    @abstractmethod
    def get_status(self) -> ProviderStatus:
        """Retorna o estado atual e metadados de conexão do dispositivo."""

    @abstractmethod
    def set_state(self, payload: dict[str, Any]) -> bool:
        """Aplica um novo estado parcial ou completo ao dispositivo."""

    @abstractmethod
    def disconnect(self) -> None:
        """Libera recursos/handles de forma segura ao encerrar ou desconectar."""
