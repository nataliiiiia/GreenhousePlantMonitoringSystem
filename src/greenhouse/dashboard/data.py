from __future__ import annotations

import sqlite3

import pandas as pd
import streamlit as st

from greenhouse.storage import ServerDatabase

COLUMNS = [
    'robot_id',
    'plant_id',
    'timestamp_ms',
    'disease_class',
    'confidence',
    'image_path',
]


@st.cache_data(ttl=2, show_spinner=False)
def load_diagnoses_df() -> tuple[pd.DataFrame, list[str]]:
    warnings: list[str] = []
    repo = ServerDatabase()
    try:
        records = repo.diagnoses.list_diagnoses()
    except sqlite3.Error as exc:
        records = []
        warnings.append(f'Помилка читання бази ({repo.db_path.name}): {exc}')
    df = pd.DataFrame(
        [
            {
                'robot_id': r.robot_id,
                'plant_id': r.plant_id,
                'timestamp_ms': r.timestamp_ms,
                'disease_class': r.disease_class,
                'confidence': r.confidence,
                'image_path': r.image_path,
            }
            for r in records
        ],
        columns=COLUMNS,
    )
    if not df.empty:
        df = df.sort_values('timestamp_ms', ascending=False, ignore_index=True)
    return df, warnings
