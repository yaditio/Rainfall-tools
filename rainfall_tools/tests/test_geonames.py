import unittest

from rainfall_tools.services.geonames import load_city_catalog


class GeoNamesTests(unittest.TestCase):
    def test_bundled_catalog_disambiguates_same_name_cities(self):
        catalog = load_city_catalog()
        self.assertEqual(dict(catalog.countries)["US"], "United States")
        cities = [city for city in catalog.cities("us") if city.name == "Springfield"]
        self.assertGreater(len(cities), 1)
        self.assertGreater(len({city.region for city in cities if city.region}), 1)
        self.assertEqual(len({city.id for city in cities}), len(cities))
        self.assertTrue(all(city.country_code == "US" and city.timezone for city in cities))
        self.assertEqual(catalog.cities("ZZ"), ())
