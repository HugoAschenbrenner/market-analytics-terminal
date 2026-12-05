"""Public entry point for Market Analytics Terminal."""
import streamlit as st

from terminal_v2 import render


st.set_page_config(
    page_title="Market Analytics Terminal",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed",
)
render()
