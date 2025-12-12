#!/bin/bash
# Setup script for Greenfield Ranking System

echo "Setting up Python environment..."
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

echo "Installing dependencies..."
pip install -r requirements.txt

echo "Setting up directories..."
mkdir -p logs results

echo "Setup complete. Run 'source venv/bin/activate' then 'uvicorn src.main:app --reload'"