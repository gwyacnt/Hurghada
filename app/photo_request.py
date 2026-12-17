"""One attributed web photo, saved as a local attachment, with no rendering or desktop tools."""
import contextlib
import os
import re
import secrets

import evidence
import features as f
import media_intent
import online_research


def caption(text, limit):
    # Credit and title are externally supplied text, never Markdown or links.
    text=' '.join((text or '').split())[:limit]
    text=re.sub(r'(?i)https?://\S+|www\.\S+','',text)
    return re.sub(r'([\\\[\]<>*_|~`#])',r'\\\1',text).strip()


def retrieve(d, preferences, job):
    import photo_lookup
    text=d['text']
    subject=media_intent.photo_subject(text,d.get('_photoSubject',''))
    if (preferences['web'] not in ('on','auto') or d.get('web',preferences['web']) not in ('on','auto')
            or online_research._STOP.search(text)):
        return 'Web search is off for this request. Enable it to look up an existing photo.',None
    if not subject or online_research.sensitive(text) or online_research.sensitive(subject) or d.get('files'):
        return 'Which public photo should I look for? Please give just the full name of the person or subject.',None
    year=d.get('_photoYear')
    if year is not None and (type(year) is not int or not 1000<=year<=9999
                             or not re.search(r'(?<!\d)'+str(year)+r'(?!\d)',text)):
        return 'Which year should the photo have been taken in? Please give the four-digit year.',None
    if job.get('cancel'):raise InterruptedError()
    job['stage']='Looking for a photo and checking its source'
    job['tools'].append('Photo search')
    job.pop('_photoUnavailable',None)
    job['web']={'status':'photo','query':subject}
    try:
        if year is not None:
            job['web']['year']=year
            found=photo_lookup.lookup(subject,job,year=year)
        else:
            found=photo_lookup.lookup(subject,job)
    except InterruptedError:raise
    except Exception as exc:
        print('Photo lookup unavailable:',type(exc).__name__,flush=True)
        return 'I couldn’t reach the photo source. Please try again later.',None
    if job.get('cancel'):raise InterruptedError()
    if not found and job.get('_photoUnavailable'):
        if year is not None:
            return f'The photo service was unavailable. I couldn’t verify a photo taken in {year}. Please try again later.',None
        return 'The photo service didn’t return a usable response. Please try again later.',None
    if year is not None and (not found or found.year!=year):
        return f'I couldn’t verify a public photo of that subject taken in {year}. Try a different year or attach a photo.',None
    if not found or found.mime not in ('image/jpeg','image/png') or not evidence._public_url(found.source):
        return 'I couldn’t verify a public photo for that name. Can you give a fuller name or a more specific spelling?',None
    label=caption(found.title,110) or caption(subject,110)
    if year is not None:label+=' · Taken in '+str(year)
    credit=caption(found.credit,145)
    answer=label+' · [Source](<'+found.source+'>)'
    if credit:answer+=' · '+credit
    ext='.jpg' if found.mime=='image/jpeg' else '.png'
    dest=f.DATA/'uploads'/('Photo-'+secrets.token_hex(16)+ext)
    fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        with os.fdopen(fd,'wb') as stream:stream.write(found.data)
        if job.get('cancel'):raise InterruptedError()
        job['web'].update(pages=1)
        return answer,dest
    except BaseException:
        with contextlib.suppress(OSError):dest.unlink()
        raise
