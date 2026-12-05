# Auto-updating MyAnimeList profile card

A galaxy-style banner for your MAL "About Me" that redraws itself from your list:

| Watching this season | Last completed anime |
|---|---|
| **Publishing manga** | **Last completed manga** |

It runs for free on GitHub. Every 30 minutes GitHub reads your public MAL list and redraws
`profile.png`. Your MAL profile shows that image, so marking a show as completed shows up
on your profile after the next run.

## Setup (about 5 minutes)

1. **Make a GitHub account** at github.com if you don't have one.
2. **Create a new public repository**, for example `mal-card`.
   (It must be public so MAL can load the image.)
3. **Upload these files**: on the repo page, click *Add file → Upload files* and drag in
   everything from this folder, including the `.github` folder.
   Windows hides folders that start with a dot in some views. If `.github` doesn't upload,
   create the file by hand instead: *Add file → Create new file*, name it
   `.github/workflows/update.yml` and paste in the contents of that file.
4. **Edit `config.json`** on GitHub (click it, then the pencil icon):
   - `"username"`: your MAL username, exactly as it is in your profile URL
   - `"display_name"`: the name shown at the top (leave `""` to use the username)
   - `"tagline"`: the text in the box under your name
5. **Turn on the robot**: open the *Actions* tab. If GitHub asks, click
   *I understand my workflows, go ahead and enable them*. Then click
   *Update MAL profile card → Run workflow*. After about 30 seconds `profile.png` appears
   in the repo.
6. **Put it on MAL**: go to MAL → *Profile → Edit Profile → About Me* and paste this,
   with `YOURGITHUB`, `mal-card` and `YOURMAL` changed to your own names:

   ```
   [center][url=https://myanimelist.net/animelist/YOURMAL][img]https://raw.githubusercontent.com/YOURGITHUB/mal-card/main/profile.png[/img][/url][/center]
   ```

   Save. The card links to your anime list when someone clicks it.

That's it. Mark shows on MAL as you normally do, and the card keeps up.

## Updates and timing

- The card refreshes **every 30 minutes**. GitHub sometimes runs a little late.
- For an **instant** update: *Actions → Update MAL profile card → Run workflow*.
- Browsers keep the old image for up to about 5 minutes, so press Ctrl+F5 to see a new one.
- GitHub pauses scheduled jobs in a repo with no new commits for 60 days. Each card change
  is a commit, so this only happens if your list doesn't change for 2 months. If it does,
  open the Actions tab and click *Enable workflow*.

## Customising

All of this is in `config.json`:

| Setting | What it does |
|---|---|
| `covers_per_section` | How many covers each section shows (default 10) |
| `covers_per_row` | Covers per row (default 5) |
| `only_airing_in_watching` | `true`: *Watching this season* only shows shows that are still airing. `false`: everything on your Watching list |
| `only_publishing_in_reading` | Same for manga that is still publishing |
| `labels` | The section titles, and the text shown when a section is empty |
| `tagline` | Text in a box under your name. Leave `""` for no box |
| `background_style` | `ghoul_dark`, `ghoul_paper`, `psycho_spiral`, `psycho_shatter`, `speedlines`, `screentone`, `panels`, `ink_red`, `blue_manga` or `galaxy` |
| `background_image` | Use your own background: upload e.g. `background.jpg` to the repo and set this to `"background.jpg"`. Leave `""` for the built-in galaxy |

## If the Action fails with "403" or "GET failed"

MAL sometimes blocks GitHub's servers from reading the public list. In that case, use the
official MAL API (free):

1. Go to <https://myanimelist.net/apiconfig> → *Create ID*.
   App type: `web`. Use any name and description. Redirect URL: `http://localhost`.
2. Copy the **Client ID** (not the secret).
3. In your GitHub repo: *Settings → Secrets and variables → Actions → New repository secret*.
   Name: `MAL_CLIENT_ID`. Value: the Client ID.
4. Run the workflow again.

Your anime and manga lists must also be public on MAL (*Account Settings → List*).

## Run it on your own computer (optional)

```
pip install pillow
python generate.py YourMalName
```
