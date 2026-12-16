# DripSense

DripSense is a web app for watching an IV drip.

You upload a video of the drip chamber. The app counts the drops, shows how fast the drip is and plays a sound for each drop. If it cannot see the chamber properly, it tells you.

## How to install

You need Python 3.14.

```
git clone https://github.com/bistaparas11-dotcom/drip-chamber-analyzer.git
cd drip-chamber-analyzer
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver --noreload
```

Then open http://127.0.0.1:8000 in your browser.

On Mac or Linux, use `source venv/bin/activate` instead of `venv\Scripts\activate`.
