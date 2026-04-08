from __future__ import annotations

import streamlit as st


def inject_app_theme() -> None:
    st.markdown(
        """
        <style>
        .stApp::before {
            content: "";
            position: fixed;
            inset: 0;
            pointer-events: none;
            z-index: 0;
            background:
                radial-gradient(circle at 12% 18%, rgba(255,255,255,0.95) 0 2px, transparent 3px),
                radial-gradient(circle at 28% 9%, rgba(255,255,255,0.75) 0 1.5px, transparent 3px),
                radial-gradient(circle at 44% 22%, rgba(255,255,255,0.85) 0 2px, transparent 3px),
                radial-gradient(circle at 63% 14%, rgba(255,255,255,0.8) 0 1.8px, transparent 3px),
                radial-gradient(circle at 79% 8%, rgba(255,255,255,0.85) 0 2px, transparent 3px),
                radial-gradient(circle at 90% 21%, rgba(255,255,255,0.7) 0 1.5px, transparent 3px),
                radial-gradient(circle at 86% 68%, rgba(255,255,255,0.85) 0 2px, transparent 3px),
                radial-gradient(circle at 18% 74%, rgba(255,255,255,0.8) 0 1.8px, transparent 3px),
                radial-gradient(circle at 37% 88%, rgba(255,255,255,0.75) 0 1.5px, transparent 3px),
                radial-gradient(circle at 67% 84%, rgba(255,255,255,0.8) 0 2px, transparent 3px),
                radial-gradient(circle at 84% 38%, rgba(182, 214, 244, 0.95) 0 72px, rgba(133, 175, 220, 0.75) 73px 108px, transparent 109px),
                radial-gradient(circle at 18% 82%, rgba(223, 239, 255, 0.9) 0 44px, rgba(174, 204, 233, 0.7) 45px 68px, transparent 69px),
                radial-gradient(circle at 70% 30%, rgba(207, 228, 249, 0.95) 0 30px, rgba(157, 190, 225, 0.65) 31px 48px, transparent 49px);
            opacity: 0.9;
        }

        .stApp::after {
            content: "";
            position: fixed;
            inset: 0;
            pointer-events: none;
            z-index: 0;
        }

        .stApp {
            background: linear-gradient(180deg, #e8f1fb 0%, #dce9f7 100%);
        }

        [data-testid="stAppViewContainer"] {
            background: linear-gradient(180deg, #e8f1fb 0%, #dce9f7 100%);
        }

        [data-testid="stAppViewContainer"] > .main,
        [data-testid="stSidebar"],
        [data-testid="stHeader"] {
            position: relative;
            z-index: 1;
        }

        [data-testid="stHeader"] {
            background: rgba(0, 0, 0, 0);
        }

        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #d5e5f6 0%, #c7dbef 100%);
            border-right: 1px solid #a8bfd8;
        }

        .block-container {
            padding-top: 0;
            padding-bottom: 2rem;
        }

        [data-testid="stHeader"] {
            min-height: 0;
        }

        div[data-testid="stMetric"] {
            background: rgba(255, 255, 255, 0.5);
            border: 1px solid #b4c9df;
            border-radius: 10px;
            padding: 0.15rem 0.35rem;
            min-height: 50px;
        }

        div[data-testid="stMetricLabel"] {
            font-size: 0.62rem;
        }

        div[data-testid="stMetricValue"] {
            font-size: 0.82rem;
        }

        div[data-testid="stPopover"] > div > button {
            border-radius: 10px;
            border: 1px solid #b3c8dd;
            background: rgba(255, 255, 255, 0.85);
            color: #1e3550;
            font-weight: 600;
            min-height: 36px;
            padding: 0.25rem 0.8rem;
        }

        div[data-testid="stInfo"] {
            background: #d9e8f7;
            border: 1px solid #afc6de;
            color: #17324d;
            border-radius: 10px;
        }

        .qualified-counter {
            display: inline-flex;
            align-items: center;
            gap: 10px;
            padding: 0.5rem 0.9rem;
            margin: 0.35rem 0 0.7rem 0;
            background: rgba(255, 255, 255, 0.72);
            border: 1px solid #a9c4de;
            border-radius: 12px;
            color: #20344f;
            font-family: Arial, sans-serif;
        }

        .qualified-counter-label {
            font-size: 0.9rem;
            font-weight: 600;
        }

        .qualified-counter-value {
            font-size: 1.15rem;
            font-weight: 700;
            color: #1c4f80;
        }

        div[data-testid="stTextInput"] input,
        div[data-testid="stNumberInput"] input,
        div[data-testid="stSelectbox"] div[data-baseweb="select"],
        div[data-testid="stMultiSelect"] div[data-baseweb="select"] {
            background: #eef4fb !important;
            border: 1px solid #b7cce0 !important;
            border-radius: 10px !important;
        }

        div[data-testid="stButton"] > button,
        div[data-testid="stDownloadButton"] > button {
            border-radius: 10px;
            border: 1px solid #b3c8dd;
            background: #ffffff;
            color: #1e3550;
            font-weight: 500;
            padding-top: 0.35rem;
            padding-bottom: 0.35rem;
            min-height: 38px;
        }

        div[data-testid="stButton"] > button[kind="primary"] {
            background: #7eaed9;
            color: white;
            border-color: #7eaed9;
            font-weight: 800 !important;
            font-size: 1.25rem !important;
            letter-spacing: 0.035em !important;
        }

        div[data-testid="stButton"] > button[kind="primary"] p,
        div[data-testid="stButton"] > button[kind="primary"] span {
            font-weight: 800 !important;
            font-size: 1.25rem !important;
            letter-spacing: 0.035em !important;
            color: #ffffff !important;
        }

        .sort-download-align {
            margin-top: 1.7rem;
        }

        span[data-baseweb="tag"] {
            background-color: #7eaed9 !important;
            color: #ffffff !important;
            border-radius: 8px !important;
            border: 1px solid #6a98c2 !important;
        }

        span[data-baseweb="tag"] svg {
            color: #ffffff !important;
        }

        h1, h2, h3 {
            color: #20344f;
        }

        p, label, .stCaption {
            color: #334e68;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
