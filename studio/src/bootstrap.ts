if (new URLSearchParams(location.search).has("legacy")) void import("./main");
else void import("./native");
