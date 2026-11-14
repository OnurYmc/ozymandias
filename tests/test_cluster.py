import numpy as np

from ozymandias.cluster import cluster_vectors


def test_separates_distinct_groups_and_leaves_noise():
    rng = np.random.default_rng(0)
    dim = 32
    centers = np.eye(dim)[:3] * 10
    groups = [c + rng.normal(scale=0.05, size=(12, dim)) for c in centers]
    noise = rng.normal(size=(4, dim)) * 10
    labels = cluster_vectors(np.vstack([*groups, noise]), min_cluster_size=3)

    group_labels = [set(labels[i * 12 : (i + 1) * 12]) for i in range(3)]
    assert all(len(g) == 1 and -1 not in g for g in group_labels)
    assert len(set.union(*group_labels)) == 3


def test_too_few_vectors_gives_no_clusters():
    labels = cluster_vectors(np.ones((2, 8)), min_cluster_size=3)
    assert list(labels) == [-1, -1]
