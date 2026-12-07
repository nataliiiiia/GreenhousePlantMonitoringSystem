import pytest

pytest.importorskip('streamlit')
pytest.importorskip('plotly')

import pandas as pd  # noqa: E402

from greenhouse.dashboard.fleet import attention_items  # noqa: E402
from greenhouse.dashboard.map_view import latest_by_plant  # noqa: E402
from greenhouse.domain.models import GraphNode, GreenhouseGraph  # noqa: E402


def _graph() -> GreenhouseGraph:
    graph = GreenhouseGraph()
    graph.nodes = {
        'Base': GraphNode('Base', 0.0, 0.0, 'base'),
        'plant_1_0': GraphNode('plant_1_0', 1.0, 0.0, 'plant', plant_x=1.8, plant_y=0.0),
        'plant_1_1': GraphNode('plant_1_1', 2.0, 0.0, 'plant', plant_x=2.8, plant_y=0.0),
    }
    graph.edges = [('Base', 'plant_1_0'), ('plant_1_0', 'plant_1_1')]
    return graph


def _diag(rows):
    return pd.DataFrame(
        rows, columns=['robot_id', 'plant_id', 'timestamp_ms', 'disease_class', 'confidence', 'image_path', 'source']
    )


def test_latest_result_wins_and_old_disease_is_not_reported():
    df = _diag(
        [
            ('Robot1', 'plant_1_0', 1000, 'Late Blight', 0.9, '', 'server_db'),
            ('Robot1', 'plant_1_0', 2000, 'No Detection', 0.0, '', 'server_db'),
            ('Robot1', 'plant_1_1', 1500, 'Spider Mites', 0.7, '', 'server_db'),
        ]
    )
    assert latest_by_plant(df)['plant_1_0']['disease_class'] == 'No Detection'

    items = attention_items(_graph(), df, [])
    texts = [i.text for i in items]
    assert len(items) == 1
    assert texts[0].startswith('Ряд 1, кущ 2: Spider Mites')
    assert items[0].plant_id == 'plant_1_1'
