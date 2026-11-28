import functools
import threading

import numpy as np
import openvino as ov


@functools.cache
def _core() -> ov.Core:
    return ov.Core()


def _shape(partial: ov.PartialShape) -> tuple[int | str, ...]:
    return tuple(d.get_length() if d.is_static else str(d) for d in partial)


class OpenVINOModel:
    """An OpenVINO model compiled for CPU inference.

    Models take one uint8 RGB batch in NHWC layout; the cast, scaling and
    any transpose are folded into the graph. Calling one gives its first
    output; ``run_all`` gives every output by name, for models with more
    than one (the unit detector's foot offsets).
    """

    def __init__(self, path: str, device: str = "CPU") -> None:
        self.path = path
        self.device = device
        self.compiled = _core().compile_model(path, device)
        self._local = threading.local()
        input_ = self.compiled.input(0)
        self.input_name: str = input_.get_any_name()
        output = self.compiled.output(0)
        self.output_name: str = output.get_any_name()
        # Its dimensions; a dynamic one is a string, not an int.
        self.output_shape: tuple[int | str, ...] = _shape(
            output.get_partial_shape()
        )
        # Every output's dimensions, by name, first output first.
        self.output_shapes: dict[str, tuple[int | str, ...]] = {
            o.get_any_name(): _shape(o.get_partial_shape())
            for o in self.compiled.outputs
        }
        # (height, width) of the images it takes.
        in_shape = input_.get_partial_shape()
        self.input_size: tuple[int, int] = (
            in_shape[1].get_length(),
            in_shape[2].get_length(),
        )

    def _request(self) -> ov.InferRequest:
        request: ov.InferRequest | None = getattr(self._local, "request", None)
        if request is None:
            request = self.compiled.create_infer_request()
            self._local.request = request
        return request

    def __call__(self, batch: np.ndarray) -> np.ndarray:
        request = self._request()
        request.infer({0: batch})
        return request.get_output_tensor(0).data.copy()

    def run_all(self, batch: np.ndarray) -> dict[str, np.ndarray]:
        """Every output for one batch, by name."""
        request = self._request()
        request.infer({0: batch})
        return {
            name: request.get_output_tensor(i).data.copy()
            for i, name in enumerate(self.output_shapes)
        }


@functools.cache
def load(path: str) -> OpenVINOModel:
    """One model per file and process, shared by every part that uses it:
    loading one isn't free."""
    return OpenVINOModel(path)
