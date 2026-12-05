"""Frozen inference shared with EC2, with the same inputs, kernels and safeguards."""
from multihorizon.live import Engine
from multihorizon.objective_live import ObjectiveEngine
from multihorizon.registry import Registry
from multihorizon.objective_registry import ObjectiveRegistry


def minute_cycle(local, provider, clock):
    # Each execution gets fresh engines; cached outputs cannot cross model pins.
    return (Engine(Registry(local/'prices.json'), provider, clock).cycle(),
            ObjectiveEngine(ObjectiveRegistry(local/'objectives.json', clock), provider, clock).cycle())
