<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>@yield('title') · Harbor Parts Co.</title>
    <style>
        body { margin: 0; font-family: system-ui, sans-serif; color: #1f2933; background: #f5f7fa; }
        header { background: #123c69; color: #fff; padding: 1rem 2rem; display: flex; justify-content: space-between; align-items: center; }
        header a { color: #fff; text-decoration: none; margin-left: 1.25rem; }
        header .brand { font-weight: 700; margin-left: 0; }
        main { max-width: 760px; margin: 2rem auto; padding: 0 1.5rem; }
        footer { text-align: center; color: #7b8794; font-size: .85rem; padding: 2rem; }
        form { background: #fff; padding: 1.5rem; border-radius: 6px; max-width: 360px; }
        label { display: block; margin-top: .75rem; }
        input { width: 100%; padding: .5rem; margin-top: .25rem; box-sizing: border-box; }
        button { margin-top: 1rem; padding: .5rem 1.25rem; background: #123c69; color: #fff; border: 0; border-radius: 4px; }
        .error { color: #b42318; margin-top: .5rem; }
    </style>
</head>
<body>
    <header>
        <a class="brand" href="{{ route('home') }}">Harbor Parts Co.</a>
        <nav>
            <a href="{{ route('home') }}">Home</a>
            <a href="{{ route('about') }}">About</a>
            <a href="{{ route('login') }}">Staff login</a>
        </nav>
    </header>
    <main>
        @yield('content')
    </main>
    <footer>&copy; {{ date('Y') }} Harbor Parts Co. · Marine hardware since 1987</footer>
</body>
</html>
