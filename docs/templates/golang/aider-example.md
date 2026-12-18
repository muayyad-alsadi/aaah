<<< @b
cmd/app/main.go:20-45
<<<<<<< SEARCH
func run(args []string) error {
...body
	return err
=======
func run(args []string) error {
...body
	return fmt.Errorf("open: %w", err)
>>>>>>> REPLACE
>>> @b
