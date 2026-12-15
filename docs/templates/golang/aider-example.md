  <<< @b
  cmd/app/main.go
  <<<<<<< SEARCH
  	return err
  =======
  	return fmt.Errorf("open: %w", err)
  >>>>>>> REPLACE
  >>> @b
