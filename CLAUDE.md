# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a **Fitbit Research Dashboard** - a Flask-based web application that collects and displays Fitbit device data for clinical research at Washington University. The system pulls data from participants' Fitbit devices and stores it in MongoDB for analysis.

## Architecture

- **Web Framework**: Flask with Flask-Login for authentication
- **Database**: MongoDB (local instance on port 27017)
- **Data Source**: Fitbit Web API (OAuth2)
- **Server**: Runs on port 7439 with HTTPS/SSL
- **Background Jobs**: systemd timers for data collection (every 15 minutes) and database backups

## Common Commands

```bash
# Install dependencies
pip install -r requirements.txt

# Run web server (requires SSL certificates in ../cert/)
python runserver.py

# Run data collection manually
python run_pull_user_data.py

# Refresh OAuth tokens
python refreshToken.py
```

## Project Structure

```
fitbit_dashboard/
├── intraday/                 # Flask application
│   ├── server.py            # Flask server setup with SSL
│   ├── routes/views.py     # Web endpoints and routes
│   ├── database_handler.py  # MongoDB operations
│   ├── flask_login_code.py  # User authentication
│   └── templates/           # HTML templates
├── requestData.py           # Fitbit API client
├── save_user_intraday.py    # Save heart rate, steps, calories
├── save_user_sleep.py       # Save sleep data
├── save_user_summary_csv.py # Export data to CSV
├── refreshToken.py          # OAuth token refresh
├── run_pull_user_data.py    # Scheduled data collection
├── run_database_backup.py   # Database backup
└── runserver.py             # Server entry point
```

## Database Collections

The MongoDB database (`fitbit_ccp`) contains:
- `user` - User accounts and Fitbit device bindings
- `dailySummary` - Daily activity summaries
- `sleep` - Sleep records
- `intradayStep`, `intradayHeart`, `intradayCalories`, etc. - Minute-by-minute data
- `requestHistory` - API request logs
- `trialHistory` - Completed trials

## Key Configuration

Located in `intraday/__init__.py`:
- MongoDB: `127.0.0.1:27017`, user `fitbit_ccp`
- Fitbit OAuth: client_id `23PGJW`
- Server: `https://dingwen-workform-2000-v6.seas.wustl.edu:7439/`

## Important Notes

- Uses Python 2 syntax (print statements without parentheses)
- Database credentials are hardcoded - do not commit sensitive information
- SSL certificates required in parent directory for HTTPS
- Requires MongoDB running locally on port 27017
